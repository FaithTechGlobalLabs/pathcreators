package checks

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
)

// fakeDesignGateway answers GET /design/status like the PathCreators gateway.
func fakeDesignGateway(t *testing.T, status int, body map[string]any) *httptest.Server {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/design/status" || r.Method != http.MethodGet {
			w.WriteHeader(http.StatusNotFound)
			return
		}
		w.Header().Set("Content-Type", "application/json")
		if r.Header.Get("Authorization") != "Bearer "+testToken {
			w.WriteHeader(http.StatusUnauthorized)
			_ = json.NewEncoder(w).Encode(map[string]any{"error": map[string]string{"message": "bad token"}})
			return
		}
		w.WriteHeader(status)
		_ = json.NewEncoder(w).Encode(body)
	}))
	t.Cleanup(srv.Close)
	return srv
}

func registered(url string) func(context.Context) (steps.DesignMCPReport, error) {
	return func(context.Context) (steps.DesignMCPReport, error) {
		return steps.DesignMCPReport{
			File: "/home/maya/.claude.json", Registered: true, URL: url + "/design/mcp",
			Helper: "/usr/local/bin/creator mcp-headers", ByCreator: true, WantURL: url + "/design/mcp",
		}, nil
	}
}

func TestDesignGatewayCheck(t *testing.T) {
	ok := fakeDesignGateway(t, 200, map[string]any{"status": "ok", "searches_used": 3, "searches_limit": 20, "searches_left": 17, "mobbin": "mobbin"})
	used := fakeDesignGateway(t, 200, map[string]any{"status": "ok", "searches_used": 20, "searches_limit": 20, "searches_left": 0, "mobbin": "mobbin"})
	canned := fakeDesignGateway(t, 200, map[string]any{"status": "ok", "searches_used": 0, "searches_limit": 20, "searches_left": 20, "mobbin": "fake"})
	unset := fakeDesignGateway(t, 200, map[string]any{"status": "ok", "searches_used": 0, "searches_limit": 20, "searches_left": 20, "mobbin": "not_configured"})
	closed := fakeDesignGateway(t, 429, map[string]any{"error": map[string]string{"message": "PathCreators design inspiration: event closed.", "pathcreators_code": "event_closed"}})
	off := fakeDesignGateway(t, 503, map[string]any{"error": map[string]string{"message": "switched off", "pathcreators_code": "design_disabled"}})
	old := httptest.NewServer(http.NotFoundHandler())
	t.Cleanup(old.Close)
	wrong := signedInSession()
	wrong.Cred.Token = "pcb_wrong"
	cases := []struct {
		name    string
		inspect func(context.Context) (steps.DesignMCPReport, error)
		s       session
		gateway string
		status  framework.Status
		text    string
	}{
		{"connected", registered(ok.URL), signedInSession(), ok.URL, framework.OK, "17 of 20 design searches left"},
		{"used up", registered(used.URL), signedInSession(), used.URL, framework.Warn, "used all 20"},
		{"mobbin not set up", registered(unset.URL), signedInSession(), unset.URL, framework.Warn, "isn't set up on the server"},
		{"design switched off", registered(off.URL), signedInSession(), off.URL, framework.Warn, "switched off on the server"},
		{"fake mobbin", registered(canned.URL), signedInSession(), canned.URL, framework.Warn, "made-up examples"},
		{"event closed", registered(closed.URL), signedInSession(), closed.URL, framework.Warn, "event closed"},
		{"token refused", registered(ok.URL), wrong, ok.URL, framework.Fail, "doesn't accept your sign-in"},
		{"older server", registered(old.URL), signedInSession(), old.URL, framework.Skip, "doesn't offer design inspiration"},
		{"unreachable", registered(ok.URL), signedInSession(), closedServer(t), framework.Fail, "can't be reached"},
		{"not signed in", registered(ok.URL), session{Err: keychain.ErrNotFound}, ok.URL, framework.Warn, "can't be tested"},
		{"not registered", func(context.Context) (steps.DesignMCPReport, error) {
			return steps.DesignMCPReport{File: "/home/maya/.claude.json"}, nil
		}, signedInSession(), ok.URL, framework.Fail, "isn't connected to design inspiration"},
		{"plain-text headers", func(context.Context) (steps.DesignMCPReport, error) {
			return steps.DesignMCPReport{Registered: true, URL: ok.URL + "/design/mcp", StoredHeaders: true}, nil
		}, signedInSession(), ok.URL, framework.Fail, "plain text"},
		{"moved gateway", func(context.Context) (steps.DesignMCPReport, error) {
			r, _ := registered(ok.URL)(context.Background())
			r.URL = "https://old.example/design/mcp"
			return r, nil
		}, signedInSession(), ok.URL, framework.Fail, "points at https://old.example/design/mcp"},
		{"old name still there", func(context.Context) (steps.DesignMCPReport, error) {
			r, _ := registered(ok.URL)(context.Background())
			r.Legacy = true
			return r, nil
		}, signedInSession(), ok.URL, framework.Warn, `old "pathcreators-design" server`},
		{"plain-text headers, by name", func(context.Context) (steps.DesignMCPReport, error) {
			return steps.DesignMCPReport{Registered: true, URL: ok.URL + "/design/mcp"}, nil
		}, signedInSession(), ok.URL, framework.Fail, `"pathcreators" server doesn't get your sign-in`},
		{"unreadable config", func(context.Context) (steps.DesignMCPReport, error) {
			return steps.DesignMCPReport{File: "/x/.claude.json", ReadErr: errors.New("bad JSON")}, nil
		}, signedInSession(), ok.URL, framework.Fail, "can't be read"},
	}
	for _, c := range cases {
		check := designGatewayCheck{
			inspect: c.inspect,
			load:    func() session { return c.s },
			address: gateway(c.gateway),
			probe:   probeDesign,
			now:     func() time.Time { return testNow },
		}
		res := check.Run(context.Background())
		if res.Status != c.status || !strings.Contains(res.Message, c.text) {
			t.Errorf("%s: %v %q", c.name, res.Status, res.Message)
		}
		if strings.Contains(res.Message+res.Fix, testToken) {
			t.Errorf("%s: the token was printed", c.name)
		}
	}
}

func TestDesignGatewayCheckIsRegistered(t *testing.T) {
	for _, c := range framework.All() {
		if c.ID() == "design-gateway" {
			return
		}
	}
	t.Fatal("design-gateway check not registered")
}
