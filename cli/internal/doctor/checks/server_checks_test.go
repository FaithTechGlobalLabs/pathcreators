package checks

import (
	"context"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
)

// fakeGateway answers like the PathCreators gateway: the token is checked first, and an
// empty body is refused with 400, before anything would reach an AI provider.
func fakeGateway(t *testing.T, policy string) (*httptest.Server, *int) {
	t.Helper()
	bodies := new(int)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/v1/messages/count_tokens" || r.Method != http.MethodPost {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		if data, _ := io.ReadAll(r.Body); len(data) > 0 {
			*bodies++
		}
		w.Header().Set("Content-Type", "application/json")
		switch {
		case r.Header.Get("Authorization") != "Bearer "+testToken:
			w.WriteHeader(http.StatusUnauthorized)
			_, _ = io.WriteString(w, `{"type":"error","error":{"type":"authentication_error","message":"bad token","pathcreators_code":"bad_token"}}`)
		case policy != "":
			w.WriteHeader(http.StatusTooManyRequests)
			_ = json.NewEncoder(w).Encode(map[string]any{"type": "error", "error": map[string]string{"type": "rate_limit_error", "message": policy, "pathcreators_code": "window_closed"}})
		default:
			w.WriteHeader(http.StatusBadRequest)
			_, _ = io.WriteString(w, `{"type":"error","error":{"type":"invalid_request_error","message":"PathCreators: the request body is not valid JSON.","pathcreators_code":"invalid_json"}}`)
		}
	}))
	t.Cleanup(srv.Close)
	return srv, bodies
}

func gateway(url string) func(context.Context) (string, bool, error) {
	return func(context.Context) (string, bool, error) { return url, false, nil }
}

func TestGatewayCheckProbesWithoutSpendingAnything(t *testing.T) {
	ok, bodies := fakeGateway(t, "")
	closed, _ := fakeGateway(t, "PathCreators: the AI window for Build Night is closed.")
	now := func() time.Time { return testNow }
	wrong := signedInSession()
	wrong.Cred.Token = "pcb_wrong"
	cases := []struct {
		name    string
		s       session
		address func(context.Context) (string, bool, error)
		status  framework.Status
		text    string
	}{
		{"accepted", signedInSession(), gateway(ok.URL), framework.OK, "accepts your sign-in"},
		{"token refused", wrong, gateway(ok.URL), framework.Fail, "doesn't accept your sign-in"},
		{"window closed", signedInSession(), gateway(closed.URL), framework.Warn, "AI window for Build Night is closed"},
		{"unreachable", signedInSession(), gateway(closedServer(t)), framework.Fail, "can't be reached"},
		{"no gateway", signedInSession(), func(context.Context) (string, bool, error) {
			return "", false, errors.New("the server named \"http://evil.example\" as its AI gateway")
		}, framework.Fail, "couldn't find the AI gateway"},
		{"not signed in", session{Err: keychain.ErrNotFound}, gateway(ok.URL), framework.Warn, "can't be tested"},
	}
	for _, c := range cases {
		res := gatewayCheck{load: func() session { return c.s }, address: c.address, probe: probeGateway, now: now}.Run(context.Background())
		if res.Status != c.status || !strings.Contains(res.Message, c.text) {
			t.Errorf("%s: %v %q", c.name, res.Status, res.Message)
		}
		if strings.Contains(res.Message+res.Fix, testToken) {
			t.Errorf("%s: the token was printed", c.name)
		}
	}
	if *bodies != 0 {
		t.Fatalf("the probe sent a request body %d time(s); it must send none", *bodies)
	}
}

func TestQuotaCheck(t *testing.T) {
	now := func() time.Time { return testNow }
	run := func(answers map[string]func() (int, string)) framework.Result {
		fetch := func(_ context.Context, url, token string) (int, []byte, error) {
			if token != testToken {
				t.Fatalf("quota asked with token %q", token)
			}
			for suffix, answer := range answers {
				if strings.HasSuffix(url, suffix) {
					status, body := answer()
					return status, []byte(body), nil
				}
			}
			return http.StatusNotFound, nil, nil
		}
		return quotaCheck{load: signedInSession, address: gateway("https://gateway.pc.example"), fetch: fetch, now: now}.Run(context.Background())
	}
	answer := func(status int, body string) func() (int, string) {
		return func() (int, string) { return status, body }
	}
	cases := []struct {
		name    string
		answers map[string]func() (int, string)
		status  framework.Status
		text    string
	}{
		{"no quota endpoint yet", nil, framework.Skip, "doesn't report quotas"},
		{"server percent", map[string]func() (int, string){"/api/creator/quota": answer(200, `{"used_pct": 42}`)}, framework.OK, "used 42%"},
		{"used and limit", map[string]func() (int, string){"/api/creator/quota": answer(200, `{"quota": {"used": 850, "limit": 1000}}`)}, framework.Warn, "used 85%"},
		{"gateway status line", map[string]func() (int, string){"/pc/status": answer(200, `{"state": "ok", "budget_used_pct": 12.5}`)}, framework.OK, "used 12%"},
		{"quota reached", map[string]func() (int, string){"/api/creator/quota": answer(200, `{"percent_used": 100}`)}, framework.Fail, "team quota reached"},
		{"window closed", map[string]func() (int, string){"/pc/status": answer(200, `{"state": "window_closed", "message": "The AI window is closed."}`)}, framework.Warn, "window is closed"},
		{"server error", map[string]func() (int, string){"/api/creator/quota": answer(503, ``)}, framework.Warn, "HTTP 503"},
	}
	for _, c := range cases {
		res := run(c.answers)
		if res.Status != c.status || !strings.Contains(res.Message, c.text) {
			t.Errorf("%s: %v %q", c.name, res.Status, res.Message)
		}
	}
	res := quotaCheck{load: func() session { return session{Err: keychain.ErrNotFound} }, now: now}.Run(context.Background())
	if res.Status != framework.Skip {
		t.Errorf("not signed in: %v %q", res.Status, res.Message)
	}
	unreachable := quotaCheck{load: signedInSession, address: gateway("https://gateway.pc.example"), now: now,
		fetch: func(context.Context, string, string) (int, []byte, error) {
			return 0, nil, errors.New("connection refused")
		}}
	if res := unreachable.Run(context.Background()); res.Status != framework.Warn || !strings.Contains(res.Message, "couldn't be reached") {
		t.Errorf("unreachable: %v %q", res.Status, res.Message)
	}
}

func TestFetchQuotaNeverFollowsTheTokenElsewhere(t *testing.T) {
	elsewhere := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) {
		t.Error("the token followed a redirect")
	}))
	defer elsewhere.Close()
	srv := httptest.NewServer(http.RedirectHandler(elsewhere.URL, http.StatusFound))
	defer srv.Close()
	status, _, err := fetchQuota(context.Background(), srv.URL+"/api/creator/quota", testToken)
	if err != nil || status != http.StatusFound {
		t.Fatalf("status %d, err %v", status, err)
	}
}
