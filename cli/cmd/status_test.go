package cmd

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/signin"
)

// usageServer answers GET /api/ai-usage/me for one token, like PathCreators does.
func usageServer(t *testing.T, token string, body map[string]any) *httptest.Server {
	t.Helper()
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/ai-usage/me", func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer "+token {
			writeJSON(w, 401, map[string]any{"detail": map[string]string{"code": "not_signed_in"}})
			return
		}
		writeJSON(w, 200, body)
	})
	srv := httptest.NewServer(mux)
	t.Cleanup(srv.Close)
	t.Setenv("PATHCREATORS_URL", srv.URL)
	t.Setenv("CREATOR_CREDENTIAL_STORE", "")
	return srv
}

func saveSignIn(t *testing.T, server, token string) {
	t.Helper()
	vault := signin.Vault{Store: newStore(t.TempDir())}
	_, err := vault.Save(signin.Credential{
		Server: server, Token: token, ExpiresAt: time.Now().Add(time.Hour), Team: "Lamplight",
	})
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = vault.Delete(server) })
}

func usageBody(percent int, status, message string) map[string]any {
	return map[string]any{
		"team_name": "Lamplight", "status": status, "percent_used": percent, "limiting": "budget",
		"budget_percent_used": percent, "used_usd": 12.8, "budget_usd": 40.0, "spend_cap_usd": 50,
		"tokens_used": 1234, "tokens_limit": 2000000, "requests_used": 12, "requests_limit": 2000,
		"rate_per_minute": 120, "message": message,
	}
}

func TestStatusShowsTheShareOfTheBudgetUsed(t *testing.T) {
	srv := usageServer(t, "pcb_status", usageBody(32, "ok", "Your team has used 32% of its AI budget."))
	saveSignIn(t, srv.URL, "pcb_status")
	code, out, errOut := execute(t, "status")
	if code != 0 {
		t.Fatalf("exit %d: %s", code, errOut)
	}
	for _, want := range []string{
		"Team        Lamplight",
		"AI budget   [######..............]  32% used  ($12.80 of $40.00)",
		"Requests    12 of 2000",
		"Your team has used 32% of its AI budget.",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %q in:\n%s", want, out)
		}
	}
	if strings.Contains(out, "pcb_status") {
		t.Error("the token must never be printed")
	}
}

func TestStatusWhenTheQuotaIsReached(t *testing.T) {
	msg := "Your team has used all of its AI budget, so AI is paused. Ask an organiser at the help desk if you need more."
	srv := usageServer(t, "pcb_full", usageBody(100, "reached", msg))
	saveSignIn(t, srv.URL, "pcb_full")
	code, out, _ := execute(t, "status")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	if !strings.Contains(out, "[####################] 100% used") || !strings.Contains(out, msg) ||
		!strings.Contains(out, "Your code is safe") {
		t.Errorf("unexpected output:\n%s", out)
	}
}

func TestStatusJSONIsTheServersAnswer(t *testing.T) {
	srv := usageServer(t, "pcb_json", usageBody(5, "ok", "Your team has used 5% of its AI budget."))
	saveSignIn(t, srv.URL, "pcb_json")
	code, out, _ := execute(t, "status", "--json")
	if code != 0 || !strings.Contains(out, `"percent_used":5`) {
		t.Fatalf("exit %d:\n%s", code, out)
	}
}

func TestStatusSignedOutOrRevoked(t *testing.T) {
	srv := usageServer(t, "pcb_good", usageBody(0, "ok", ""))
	code, _, errOut := execute(t, "status")
	if code != 1 || !strings.Contains(errOut, "Run: creator login") {
		t.Fatalf("not signed in: exit %d, %s", code, errOut)
	}
	saveSignIn(t, srv.URL, "pcb_revoked")
	code, _, errOut = execute(t, "status")
	if code != 1 || !strings.Contains(errOut, "isn't valid any more") {
		t.Fatalf("revoked: exit %d, %s", code, errOut)
	}
}

func TestStatusNotSetUpYet(t *testing.T) {
	body := usageBody(0, "not_set_up", "Your team's AI budget is set up when the team is approved.")
	srv := usageServer(t, "pcb_new", body)
	saveSignIn(t, srv.URL, "pcb_new")
	_, out, _ := execute(t, "status")
	if !strings.Contains(out, "not set up yet") || strings.Contains(out, "% used") {
		t.Errorf("unexpected output:\n%s", out)
	}
}

func TestBarStaysInItsBox(t *testing.T) {
	for _, p := range []int{-5, 0, 4, 5, 50, 99, 100, 140} {
		if b := bar(p); len(b) != 22 {
			t.Errorf("bar(%d) = %q", p, b)
		}
	}
}
