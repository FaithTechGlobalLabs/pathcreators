package cmd

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/launch"
)

var helpRequests atomic.Int32

type launched struct {
	claude string
	args   []string
	dir    string
}

// sessionServer is a PathCreators server (and its gateway) for a builder whose window is open.
func sessionServer(t *testing.T, closesIn time.Duration) (*httptest.Server, *atomic.Int32) {
	t.Helper()
	var hits atomic.Int32
	mux := http.NewServeMux()
	var srv *httptest.Server
	mux.HandleFunc("/api/creator/session", func(w http.ResponseWriter, r *http.Request) {
		hits.Add(1)
		if r.Header.Get("Authorization") != "Bearer pcb_launch" {
			w.WriteHeader(401)
			return
		}
		now := time.Now().UTC()
		writeJSON(w, 200, map[string]any{
			"builder_name": "Maya Haddad",
			"team":         map[string]any{"id": "t1", "name": "Lamplight", "status": "approved"},
			"event": map[string]any{"id": "e1", "name": "Build Night Beirut", "timezone": "Asia/Beirut",
				"window_opens_at": now.Add(-time.Hour), "window_closes_at": now.Add(closesIn)},
			"window":          map[string]any{"state": "open"},
			"ai_access":       true,
			"ai":              map[string]any{"status": "ok", "percent_used": 12, "budget_percent_used": 12, "message": "Your team has used 12% of its AI budget."},
			"skill_level":     "experienced",
			"project_summary": nil,
			"repository":      map[string]any{"name": "lamplight", "full_name": "faithtech-pc/lamplight", "url": "https://github.com/faithtech-pc/lamplight"},
			"deploy":          map[string]any{"state": "never_deployed", "app_url": nil},
			"team_page_url":   "https://pc.example/teams/t1",
			"plugin":          nil,
			"server_time":     now,
			"max_age_seconds": 60,
		})
	})
	mux.HandleFunc("/api/gateway/client-config", func(w http.ResponseWriter, r *http.Request) {
		writeJSON(w, 200, map[string]string{"base_url": srv.URL})
	})
	mux.HandleFunc("/healthz", func(w http.ResponseWriter, r *http.Request) { fmt.Fprint(w, "ok") })
	mux.HandleFunc("/api/help/creator", func(w http.ResponseWriter, r *http.Request) {
		var body struct {
			Message      string          `json:"message"`
			DoctorReport json.RawMessage `json:"doctor_report"`
		}
		if r.Header.Get("Authorization") != "Bearer pcb_launch" || json.NewDecoder(r.Body).Decode(&body) != nil || len(body.DoctorReport) == 0 {
			w.WriteHeader(400)
			return
		}
		helpRequests.Add(1)
		writeJSON(w, 201, map[string]any{"id": "h1", "status": "open", "redactions": 0, "team_page_url": "https://pc.example/teams/t1"})
	})
	srv = httptest.NewServer(mux)
	t.Cleanup(srv.Close)
	return srv, &hits
}

func launchHome(t *testing.T, server string) string {
	t.Helper()
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(home, ".config"))
	t.Setenv("XDG_CACHE_HOME", filepath.Join(home, ".cache"))
	t.Setenv("CLAUDE_CONFIG_DIR", filepath.Join(home, ".claude"))
	t.Setenv("PATHCREATORS_URL", server)
	t.Setenv("CREATOR_CREDENTIAL_STORE", "")
	bin := filepath.Join(home, "bin")
	_ = os.MkdirAll(bin, 0o700)
	if err := os.WriteFile(filepath.Join(bin, "claude"), []byte("#!/bin/sh\n"), 0o755); err != nil {
		t.Fatal(err)
	}
	t.Setenv("PATH", bin+string(os.PathListSeparator)+os.Getenv("PATH"))
	t.Chdir(home)
	return home
}

// sessionLog is the session log in the test home's cache folder: ~/.cache/pathcreators
// (XDG_CACHE_HOME) on Linux, ~/Library/Caches/PathCreators on macOS.
func sessionLog(t *testing.T) string {
	t.Helper()
	dir, err := cacheDir()
	if err != nil {
		t.Fatal(err)
	}
	return filepath.Join(dir, launch.SessionLogFile)
}

func captureLaunch(t *testing.T) *launched {
	t.Helper()
	got := &launched{}
	saved := execClaude
	execClaude = func(claude string, args []string, dir string) error {
		got.claude, got.args, got.dir = claude, args, dir
		return nil
	}
	t.Cleanup(func() { execClaude = saved })
	return got
}

func runCreator(t *testing.T, stdin string, args ...string) (int, string, string) {
	t.Helper()
	root := newRootCmd()
	root.SetIn(strings.NewReader(stdin))
	var out, errOut strings.Builder
	code := run(t.Context(), root, args, &out, &errOut)
	return code, out.String(), errOut.String()
}

func TestCreatorWithNoArgumentsShowsTheBannerAndStartsClaudeCode(t *testing.T) {
	srv, hits := sessionServer(t, 3*time.Hour)
	home := launchHome(t, srv.URL)
	saveSignIn(t, srv.URL, "pcb_launch")
	got := captureLaunch(t)

	started := time.Now()
	code, _, errOut := runCreator(t, "", "--", "-p", "hello")
	if code != 0 {
		t.Fatalf("exit %d:\n%s", code, errOut)
	}
	if took := time.Since(started); took > 5*time.Second {
		t.Fatalf("took %s (CRT-01: within 5 s)", took)
	}
	for _, want := range []string{"PathCreators · Creator", "Team Lamplight · Build Night Beirut", "AI budget 12% used", "runs Claude Code", "✓ Signed in as Maya Haddad", "Starting Claude Code in ~"} {
		if !strings.Contains(errOut, want) {
			t.Errorf("stderr lacks %q:\n%s", want, errOut)
		}
	}
	if !strings.HasSuffix(got.claude, filepath.Join("bin", "claude")) || got.dir != home {
		t.Fatalf("%+v", got)
	}
	args := strings.Join(got.args, " ")
	if !strings.HasPrefix(args, "--settings ") || !strings.HasSuffix(args, " -p hello") || strings.Contains(args, "--plugin-dir") {
		t.Fatalf("claude args: %s", args)
	}
	var settings map[string]any
	data, err := os.ReadFile(got.args[1])
	if err != nil || json.Unmarshal(data, &settings) != nil {
		t.Fatal(err)
	}
	if settings["outputStyle"] != "faithtech:FaithTech Experienced" {
		t.Fatal(settings["outputStyle"])
	}
	if env := settings["env"].(map[string]any); env["ANTHROPIC_BASE_URL"] != srv.URL {
		t.Fatal(env)
	}
	if info, _ := os.Stat(got.args[1]); info.Mode().Perm() != 0o600 {
		t.Fatalf("session settings mode %v", info.Mode())
	}

	// The status line and hooks reuse the cached status: no new request within the minute.
	for range 3 {
		code, out, _ := runCreator(t, `{"session_id":"x"}`, "statusline")
		if code != 0 || !strings.HasPrefix(out, "PathCreators · Team Lamplight · AI budget 12% used · 2 h 59 m left") {
			t.Fatalf("statusline: %d %q", code, out)
		}
	}
	fakeClone(t)
	code, out, _ := runCreator(t, `{"session_id":"x","source":"startup","cwd":"/work/lamplight/src"}`, "hook", "session-start")
	if code != 0 || !strings.Contains(out, "experienced builder") {
		t.Fatalf("hook in the team repo: %d %s", code, out)
	}
	code, out, _ = runCreator(t, `{"session_id":"x","source":"startup","cwd":"/work/other-project"}`, "hook", "session-start")
	if code != 0 || out != "" {
		t.Fatalf("hook outside the team repo must stay silent: %d %q", code, out)
	}
	code, out, _ = runCreator(t, "", "session", "--command")
	if code != 0 || !strings.Contains(out, "AI budget   12% used") {
		t.Fatalf("session: %d %s", code, out)
	}
	if n := hits.Load(); n != 1 {
		t.Fatalf("%d status requests, want 1", n)
	}
	t.Setenv("PATHCREATORS_SESSION", "creator")
	code, _, _ = runCreator(t, `{"reason":"prompt_input_exit"}`, "hook", "session-end")
	log, _ := os.ReadFile(sessionLog(t))
	if code != 0 || !strings.Contains(string(log), `"event":"start"`) || !strings.Contains(string(log), `"reason":"prompt_input_exit"`) {
		t.Fatalf("session log: %s", log)
	}
}

func TestCreatorDoesNotStartWhenTheEventHasEnded(t *testing.T) {
	srv, _ := sessionServer(t, -time.Minute)
	launchHome(t, srv.URL)
	saveSignIn(t, srv.URL, "pcb_launch")
	got := captureLaunch(t)
	code, _, errOut := runCreator(t, "")
	if code != 1 || got.claude != "" {
		t.Fatalf("exit %d, launched %+v", code, got)
	}
	for _, want := range []string{"Tonight's event has ended", "Your code is safe", "› git push", "Claude Code didn't start"} {
		if !strings.Contains(errOut, want) {
			t.Errorf("stderr lacks %q:\n%s", want, errOut)
		}
	}
}

func TestCreatorWhenNotSignedIn(t *testing.T) {
	srv, _ := sessionServer(t, time.Hour)
	launchHome(t, srv.URL)
	got := captureLaunch(t)
	code, _, errOut := runCreator(t, "")
	if code != 1 || got.claude != "" || !strings.Contains(errOut, "› creator login") {
		t.Fatalf("exit %d:\n%s", code, errOut)
	}
	code, out, _ := runCreator(t, "", "statusline")
	if code != 0 || !strings.Contains(out, "not signed in: run creator login") {
		t.Fatalf("statusline: %q", out)
	}
	code, out, _ = runCreator(t, "{}", "hook", "prompt")
	if code != 0 || out != "" {
		t.Fatalf("a hook never fails Claude Code: %d %q", code, out)
	}
}

func TestStrayWordsAreStillAMistypedCommand(t *testing.T) {
	code, _, errOut := execute(t, "statsu")
	if code != 1 || !strings.Contains(errOut, "creator --help") {
		t.Fatalf("%d %s", code, errOut)
	}
}

func TestHelpMeShowsWhereToGetHelpAndTheReport(t *testing.T) {
	srv, _ := sessionServer(t, time.Hour)
	launchHome(t, srv.URL)
	saveSignIn(t, srv.URL, "pcb_launch")
	useChecks(t)
	before := helpRequests.Load()
	code, out, _ := runCreator(t, "", "help-me")
	for _, want := range []string{"How to get help", "https://pc.example/teams/t1", "creator doctor --send", "Report (Creator"} {
		if !strings.Contains(out, want) {
			t.Errorf("help-me lacks %q:\n%s", want, out)
		}
	}
	if code != 0 || strings.Contains(out, "pcb_launch") || helpRequests.Load() != before {
		t.Fatalf("exit %d, the token was printed, or it sent without --send:\n%s", code, out)
	}
	// /help-me inside Claude Code sends the request (E11.S2's API).
	code, out, _ = runCreator(t, "", "help-me", "--send", "--command", "--message", "Sent with /help-me from Claude Code.")
	if code != 0 || helpRequests.Load() != before+1 || !strings.Contains(out, "Sent. Your event's organisers have your request") {
		t.Fatalf("send: %d\n%s", code, out)
	}
	// Not signed in: inside Claude Code it still exits 0 and says why.
	t.Setenv("XDG_CONFIG_HOME", t.TempDir())
	t.Setenv("PATHCREATORS_URL", srv.URL+"/other")
	code, _, errOut := runCreator(t, "", "help-me", "--send", "--command")
	if code != 0 || !strings.Contains(errOut, "wasn't sent") {
		t.Fatalf("%d %s", code, errOut)
	}
}

func TestUpdateWhenTheServerOffersNoRelease(t *testing.T) {
	srv, _ := sessionServer(t, time.Hour)
	launchHome(t, srv.URL)
	code, out, errOut := runCreator(t, "", "update")
	if code != 0 || !strings.Contains(out, "doesn't offer Creator updates yet") {
		t.Fatalf("%d %s %s", code, out, errOut)
	}
}

// fakeClone makes /work/lamplight (and below) a clone of the team repository for the hooks.
func fakeClone(t *testing.T) {
	t.Helper()
	saved := hookGit
	hookGit = func(_ context.Context, dir string, args ...string) (string, error) {
		switch {
		case !strings.HasPrefix(dir, "/work/lamplight"):
			return "", errors.New("not a git repository")
		case args[0] == "rev-parse":
			return "/work/lamplight\n", nil
		default:
			return "https://github.com/faithtech-pc/lamplight.git\n", nil
		}
	}
	t.Cleanup(func() { hookGit = saved })
}

func TestHooksStaySilentOutsideALiveOpenEvent(t *testing.T) {
	inRepo := `{"session_id":"y","source":"startup","cwd":"/work/lamplight"}`
	// The window has closed: nothing, even in the team repo.
	srv, _ := sessionServer(t, -time.Minute)
	launchHome(t, srv.URL)
	saveSignIn(t, srv.URL, "pcb_launch")
	fakeClone(t)
	for _, hook := range []string{"session-start", "prompt"} {
		if code, out, _ := runCreator(t, inRepo, "hook", hook); code != 0 || out != "" {
			t.Fatalf("%s after the window: %d %q", hook, code, out)
		}
	}
	// No live status (the server refuses the sign-in): nothing.
	srv2, _ := sessionServer(t, time.Hour)
	launchHome(t, srv2.URL)
	saveSignIn(t, srv2.URL, "pcb_someone_else")
	if code, out, _ := runCreator(t, inRepo, "hook", "session-start"); code != 0 || out != "" {
		t.Fatalf("no live status: %d %q", code, out)
	}
	// Live, open, in the repo: the welcome; and the prompt hook keeps quiet until a reminder is due.
	launchHome(t, srv2.URL)
	saveSignIn(t, srv2.URL, "pcb_launch")
	if _, out, _ := runCreator(t, inRepo, "hook", "session-start"); !strings.Contains(out, "Welcome, Maya") {
		t.Fatalf("%q", out)
	}
	// Plain claude's session end isn't logged.
	t.Setenv("PATHCREATORS_SESSION", "")
	launchHome(t, srv2.URL)
	runCreator(t, `{"reason":"other"}`, "hook", "session-end")
	if _, err := os.Stat(sessionLog(t)); !os.IsNotExist(err) {
		t.Fatal("logged a plain claude session")
	}
}

func TestTheCachedStatusIsNeverShownForAnotherSignIn(t *testing.T) {
	srv, hits := sessionServer(t, time.Hour)
	launchHome(t, srv.URL)
	saveSignIn(t, srv.URL, "pcb_launch")
	if _, out, _ := runCreator(t, "{}", "statusline"); !strings.Contains(out, "Team Lamplight") {
		t.Fatal(out)
	}
	// Someone else signs in on this computer (their token isn't accepted by this fake server):
	// within the same minute, Maya's team must not show.
	saveSignIn(t, srv.URL, "pcb_other_builder")
	if _, out, _ := runCreator(t, "{}", "statusline"); strings.Contains(out, "Lamplight") {
		t.Fatalf("another sign-in saw the cached team: %s", out)
	}
	if hits.Load() != 2 {
		t.Fatalf("the new sign-in must ask the server: %d requests", hits.Load())
	}
	// Signing out forgets the cache file.
	forgetSessionCache()
	dir, _ := cacheDir()
	if _, err := os.Stat(filepath.Join(dir, "session.json")); !os.IsNotExist(err) {
		t.Fatal("cache kept")
	}
}
