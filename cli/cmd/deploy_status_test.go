package cmd

import (
	"context"
	"net/http"
	"net/http/httptest"
	"os/exec"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"
)

const deployApp = "https://lamplight.beirut.apps.example"

// deploysServer answers GET /api/creator/deploys for one token: first `before`, then `after`.
func deploysServer(t *testing.T, token string, before, after map[string]any) (*httptest.Server, *atomic.Int32) {
	t.Helper()
	var calls atomic.Int32
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/creator/deploys", func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer "+token {
			writeJSON(w, 401, map[string]any{"detail": map[string]string{"code": "not_signed_in"}})
			return
		}
		if calls.Add(1) == 1 {
			writeJSON(w, 200, before)
			return
		}
		writeJSON(w, 200, after)
	})
	srv := httptest.NewServer(mux)
	t.Cleanup(srv.Close)
	t.Setenv("PATHCREATORS_URL", srv.URL)
	t.Setenv("CREATOR_CREDENTIAL_STORE", "")
	saved := deploySleep
	deploySleep = func(context.Context, time.Duration) error { return nil }
	t.Cleanup(func() { deploySleep = saved })
	return srv, &calls
}

func deployRow(sha, status, message string) map[string]any {
	finished := any(nil)
	if status != "in_progress" {
		finished = "2026-11-29T18:05:00Z"
	}
	row := map[string]any{
		"id": "d1", "commit_sha": sha, "short_sha": sha[:7], "status": status,
		"started_at": "2026-11-29T18:00:00Z", "finished_at": finished,
		"log_url": "https://github.com/faithtech-pc/lamplight/actions/runs/77/attempts/1",
		"actor":   "maya", "message": nil,
	}
	if message != "" {
		row["message"] = message
	}
	return row
}

func deploysBody(state string, live map[string]any, recent ...map[string]any) map[string]any {
	var latest any
	if len(recent) > 0 {
		latest = recent[0]
	}
	if recent == nil {
		recent = []map[string]any{}
	}
	return map[string]any{"team_id": "t1", "state": state, "app_url": deployApp, "live": live, "latest": latest, "recent": recent}
}

func TestDeployStatusWaitFollowsThePushedCommitUntilLive(t *testing.T) {
	sha := strings.Repeat("ab", 20)
	done := deployRow(sha, "succeeded", "")
	srv, calls := deploysServer(t, "pcb_dep", deploysBody("deploying", nil, deployRow(sha, "in_progress", "")), deploysBody("live", done, done))
	saveSignIn(t, srv.URL, "pcb_dep")
	code, out, errOut := execute(t, "deploy-status", "--wait", "--commit", sha[:10])
	if code != 0 {
		t.Fatalf("exit %d: %s%s", code, out, errOut)
	}
	for _, want := range []string{"Following the deploy of ababab", "Going live", "✓ Live: abababa is live at " + deployApp} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %q in:\n%s", want, out)
		}
	}
	if calls.Load() < 2 {
		t.Errorf("%d requests", calls.Load())
	}
	if strings.Contains(out+errOut, "pcb_dep") {
		t.Error("the token must never be printed")
	}
}

func TestDeployStatusWaitExplainsAFailureWithExit1(t *testing.T) {
	good, bad := strings.Repeat("aa", 20), strings.Repeat("bb", 20)
	live := deployRow(good, "succeeded", "")
	body := deploysBody("failed", live, deployRow(bad, "failed", "cancelled"), live)
	srv, _ := deploysServer(t, "pcb_dep", body, body)
	saveSignIn(t, srv.URL, "pcb_dep")
	code, out, _ := execute(t, "deploy-status", "--wait", "--commit", bad)
	if code != 1 {
		t.Fatalf("exit %d:\n%s", code, out)
	}
	for _, want := range []string{"✕ bbbbbbb didn't go live", "It said: cancelled", "(aaaaaaa) is still live at " + deployApp, "gh run view 77 --log-failed"} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %q in:\n%s", want, out)
		}
	}
}

func TestDeployStatusOnceAndAsJSON(t *testing.T) {
	sha := strings.Repeat("cd", 20)
	done := deployRow(sha, "succeeded", "")
	body := deploysBody("live", done, done)
	srv, _ := deploysServer(t, "pcb_dep", body, body)
	saveSignIn(t, srv.URL, "pcb_dep")
	code, out, _ := execute(t, "deploy-status")
	if code != 0 || !strings.Contains(out, "Live app    "+deployApp) || !strings.Contains(out, "Deploy      cdcdcdc is live") {
		t.Fatalf("exit %d:\n%s", code, out)
	}
	code, out, _ = execute(t, "deploy-status", "--json")
	if code != 0 || !strings.Contains(out, `"state":"live"`) {
		t.Fatalf("exit %d:\n%s", code, out)
	}
}

func TestDeployStatusRefusesWhatIsntACommitAndAMissingSignIn(t *testing.T) {
	srv, _ := deploysServer(t, "pcb_dep", deploysBody("live", nil), deploysBody("live", nil))
	saveSignIn(t, srv.URL, "pcb_dep")
	code, _, errOut := execute(t, "deploy-status", "--wait", "--commit", "main; rm -rf /")
	if code != 3 || !strings.Contains(errOut, "isn't a commit id") {
		t.Fatalf("exit %d: %s", code, errOut)
	}
	t.Setenv("PATHCREATORS_URL", "http://127.0.0.1:1")
	code, _, errOut = execute(t, "deploy-status")
	if code != 3 || !strings.Contains(errOut, "creator login") {
		t.Fatalf("exit %d: %s", code, errOut)
	}
}

// git runs git in dir for the test, as a named author.
func git(t *testing.T, dir string, args ...string) string {
	t.Helper()
	cmd := exec.Command("git", append([]string{"-c", "user.name=Test", "-c", "user.email=t@example.org", "-c", "init.defaultBranch=main"}, args...)...)
	cmd.Dir = dir
	out, err := cmd.CombinedOutput()
	if err != nil {
		t.Fatalf("git %v: %v\n%s", args, err, out)
	}
	return strings.TrimSpace(string(out))
}

// Maya pushes X, Daniel pushes Y on top of it before X's run starts, and GitHub deploys only
// Y. Maya's computer hasn't seen Y: --wait fetches main once and reports X live through Y.
func TestDeployStatusWaitFindsXLiveThroughATeammatesNewerPush(t *testing.T) {
	if _, err := exec.LookPath("git"); err != nil {
		t.Skip("needs git")
	}
	root := t.TempDir()
	bare := filepath.Join(root, "lamplight.git")
	git(t, root, "init", "-q", "--bare", bare)
	maya, daniel := filepath.Join(root, "maya"), filepath.Join(root, "daniel")
	git(t, root, "clone", "-q", bare, maya)
	git(t, maya, "commit", "-q", "--allow-empty", "-m", "start")
	git(t, maya, "push", "-q", "origin", "HEAD:main")
	git(t, root, "clone", "-q", bare, daniel)
	git(t, maya, "commit", "-q", "--allow-empty", "-m", "X: one question at a time")
	git(t, maya, "push", "-q", "origin", "HEAD:main")
	x := git(t, maya, "rev-parse", "HEAD")
	git(t, daniel, "pull", "-q", "origin", "main")
	git(t, daniel, "commit", "-q", "--allow-empty", "-m", "Y: a progress line")
	git(t, daniel, "push", "-q", "origin", "HEAD:main")
	y := git(t, daniel, "rev-parse", "HEAD")

	done := deployRow(y, "succeeded", "")
	body := deploysBody("live", done, done) // X's own run was skipped
	srv, _ := deploysServer(t, "pcb_dep", body, body)
	saveSignIn(t, srv.URL, "pcb_dep")
	t.Chdir(maya)
	code, out, errOut := execute(t, "deploy-status", "--wait")
	if code != 0 {
		t.Fatalf("exit %d:\n%s%s", code, out, errOut)
	}
	want := "✓ Live: " + x[:7] + " (in " + y[:7] + ", a newer push that includes it) is live at " + deployApp
	if !strings.Contains(out, want) {
		t.Fatalf("missing %q in:\n%s", want, out)
	}
	if strings.Contains(out, "Check that it was pushed") {
		t.Fatalf("the wrong hint:\n%s", out)
	}
}

func TestDeployStatusWaitCouldNotCheckExits3(t *testing.T) {
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/creator/deploys", func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(http.StatusBadGateway) })
	srv := httptest.NewServer(mux)
	t.Cleanup(srv.Close)
	t.Setenv("PATHCREATORS_URL", srv.URL)
	t.Setenv("CREATOR_CREDENTIAL_STORE", "")
	saveSignIn(t, srv.URL, "pcb_dep")
	savedSleep, savedNow := deploySleep, nowFunc
	now := time.Date(2026, 11, 29, 19, 0, 0, 0, time.UTC)
	nowFunc = func() time.Time { return now }
	deploySleep = func(_ context.Context, d time.Duration) error { now = now.Add(d); return nil }
	t.Cleanup(func() { deploySleep, nowFunc = savedSleep, savedNow })
	code, out, _ := execute(t, "deploy-status", "--wait", "--commit", strings.Repeat("ab", 20), "--timeout", "2m")
	if code != 3 {
		t.Fatalf("exit %d:\n%s", code, out)
	}
	if !strings.Contains(out, "Couldn't check whether abababa went live") || strings.Contains(out, "didn't go live") {
		t.Fatalf("got:\n%s", out)
	}
}
