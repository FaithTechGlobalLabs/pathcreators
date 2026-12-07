package cmd

// The E06.S5 demo, as an automated test, with the real creator program in a sandboxed home
// folder against a fake PathCreators server and AI gateway:
//
//  1. setup lists its changes, signs in and points Claude Code at the gateway; a re-run
//     changes nothing;
//  2. break the config (settings.json edited, the sign-in removed): doctor reports it;
//  3. setup again repairs it, and doctor passes;
//  4. uninstall leaves the home folder exactly as it was before PathCreators, with the
//     builder's other Claude Code settings intact and the token revoked on the server.
//
// The same flow runs against the real local backend in cli/demo/e06s5/demo.sh.

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"sort"
	"strings"
	"sync"
	"testing"
)

// demoServer is a stand-in for the PathCreators server and its AI gateway.
type demoServer struct {
	mu      sync.Mutex
	api     *httptest.Server
	gateway *httptest.Server
	issued  []string
	revoked map[string]bool
	probes  int
}

func newDemoServer(t *testing.T) *demoServer {
	t.Helper()
	d := &demoServer{revoked: map[string]bool{}}
	d.gateway = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Method != http.MethodPost || r.URL.Path != "/v1/messages/count_tokens" {
			writeJSON(w, 404, map[string]any{"type": "error", "error": map[string]string{"type": "not_found_error", "message": "not served"}})
			return
		}
		d.mu.Lock()
		d.probes++
		d.mu.Unlock()
		if !d.live(r) {
			writeJSON(w, 401, map[string]any{"type": "error", "error": map[string]string{"type": "authentication_error", "message": "bad token", "pathcreators_code": "bad_token"}})
			return
		}
		if body, _ := io.ReadAll(r.Body); len(body) > 0 {
			t.Errorf("the doctor's gateway probe sent a body: it must never reach an AI provider")
		}
		writeJSON(w, 400, map[string]any{"type": "error", "error": map[string]string{"type": "invalid_request_error", "message": "not JSON", "pathcreators_code": "invalid_json"}})
	}))
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/gateway/client-config", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, 200, map[string]string{"base_url": d.gateway.URL, "attribution": "runs Claude Code"})
	})
	mux.HandleFunc("POST /api/creator/device/code", func(w http.ResponseWriter, _ *http.Request) {
		writeJSON(w, 200, map[string]any{
			"device_code": "dc", "user_code": "WDJB-MJHT", "verification_uri": d.api.URL + "/device",
			"verification_uri_complete": d.api.URL + "/device#code=WDJB-MJHT", "expires_in": 600, "interval": 1,
		})
	})
	mux.HandleFunc("POST /api/creator/device/token", func(w http.ResponseWriter, _ *http.Request) {
		d.mu.Lock()
		token := fmt.Sprintf("pcb_demo%040d", len(d.issued))
		d.issued = append(d.issued, token)
		d.mu.Unlock()
		writeJSON(w, 200, map[string]any{
			"access_token": token, "token_type": "Bearer", "expires_in": 3600,
			"expires_at": "2099-01-02T23:30:00Z", "access_ends_at": "2099-01-01T23:30:00Z",
			"builder": map[string]string{"display_name": "Maya", "email": "maya@example.org"},
			"team":    map[string]string{"id": "t1", "name": "Lamplight", "status": "approved"},
			"event":   map[string]string{"id": "e1", "name": "Build Night Beirut"},
		})
	})
	mux.HandleFunc("GET /api/creator/me", func(w http.ResponseWriter, r *http.Request) {
		if !d.live(r) {
			writeJSON(w, 401, map[string]any{"detail": map[string]string{"code": "not_signed_in"}})
			return
		}
		writeJSON(w, 200, map[string]any{
			"builder": map[string]string{"display_name": "Maya"}, "team": map[string]string{"name": "Lamplight"},
			"access_ends_at": "2099-01-01T23:30:00Z", "ai_access": true,
		})
	})
	mux.HandleFunc("POST /api/creator/logout", func(w http.ResponseWriter, r *http.Request) {
		if !d.live(r) {
			writeJSON(w, 401, map[string]any{"detail": map[string]string{"code": "not_signed_in"}})
			return
		}
		d.mu.Lock()
		d.revoked[strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")] = true
		d.mu.Unlock()
		w.WriteHeader(204)
	})
	d.api = httptest.NewServer(mux)
	t.Cleanup(d.api.Close)
	t.Cleanup(d.gateway.Close)
	return d
}

func (d *demoServer) live(r *http.Request) bool {
	token := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
	d.mu.Lock()
	defer d.mu.Unlock()
	for _, t := range d.issued {
		if t == token && !d.revoked[token] {
			return true
		}
	}
	return false
}

// sandbox is a throwaway home folder with the real creator installed in it.
type sandbox struct {
	t       *testing.T
	home    string
	creator string
	env     []string
}

func newSandbox(t *testing.T, server string) *sandbox {
	t.Helper()
	// No symlinks in the sandbox's own path (macOS's temp dir is under /var, a link to
	// /private/var): setup writes the real path of creator into settings.json.
	root, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	home := filepath.Join(root, "home")
	tools := filepath.Join(root, "tools") // outside home: Claude Code, installed by the builder
	for _, d := range []string{filepath.Join(root, "tmp"), filepath.Join(home, ".local", "bin"), filepath.Join(home, ".config"), filepath.Join(home, ".claude"), tools} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	// --version, and "claude mcp add-json / remove --scope user" for the design gateway step
	// (one server is all setup adds, so the fake keeps just that one in .claude.json; like
	// Claude Code, remove leaves the file, with no servers).
	fakeClaude := "#!/bin/sh\n[ \"$1\" = --version ] && echo '2.1.332 (Claude Code)' && exit 0\n" +
		"cfg=\"${CLAUDE_CONFIG_DIR:-$HOME}/.claude.json\"\n" +
		"[ \"$1 $2\" = \"mcp add-json\" ] && printf '{\"mcpServers\":{\"%s\":%s}}\\n' \"$5\" \"$6\" > \"$cfg\" && exit 0\n" +
		"[ \"$1 $2\" = \"mcp remove\" ] && printf '{\"mcpServers\":{}}\\n' > \"$cfg\" && exit 0\n" +
		"exit 1\n"
	if err := os.WriteFile(filepath.Join(tools, "claude"), []byte(fakeClaude), 0o755); err != nil {
		t.Fatal(err)
	}
	s := &sandbox{t: t, home: home, creator: filepath.Join(home, ".local", "bin", "creator")}
	// The folder Creator's own folder goes in, which every real home has (~/.config, or
	// ~/Library/Application Support on macOS).
	if err := os.MkdirAll(filepath.Dir(s.creatorDir()), 0o755); err != nil {
		t.Fatal(err)
	}
	s.env = []string{
		"HOME=" + home,
		"XDG_CONFIG_HOME=" + filepath.Join(home, ".config"),
		"XDG_CACHE_HOME=" + filepath.Join(home, ".cache"),
		"CLAUDE_CONFIG_DIR=" + filepath.Join(home, ".claude"),
		"PATH=" + filepath.Join(home, ".local", "bin") + ":" + tools + ":/usr/bin:/bin",
		"PATHCREATORS_URL=" + server,
		"CREATOR_CREDENTIAL_STORE=file", // never the developer's real keyring
		"CREATOR_NO_BROWSER=1",
		"TMPDIR=" + filepath.Join(root, "tmp"),
	}
	return s
}

// install builds creator into the sandbox, the way install.sh puts it in ~/.local/bin.
func (s *sandbox) install() {
	s.t.Helper()
	build := exec.Command("go", "build", "-o", s.creator, "github.com/estephanbe/pathcreators/cli")
	build.Env = append(os.Environ(), "CGO_ENABLED=0")
	if out, err := build.CombinedOutput(); err != nil {
		s.t.Fatalf("go build: %v\n%s", err, out)
	}
}

func (s *sandbox) run(args ...string) (int, string) {
	s.t.Helper()
	c := exec.Command(s.creator, args...)
	c.Env = s.env
	c.Dir = s.home
	var out bytes.Buffer
	c.Stdout, c.Stderr = &out, &out
	err := c.Run()
	code := 0
	if ee, ok := err.(*exec.ExitError); ok {
		code = ee.ExitCode()
	} else if err != nil {
		s.t.Fatalf("creator %v: %v", args, err)
	}
	s.t.Logf("$ creator %s  (exit %d)\n%s", strings.Join(args, " "), code, out.String())
	return code, out.String()
}

// snapshot lists every file and folder under the home folder, with file contents.
func (s *sandbox) snapshot() map[string]string {
	s.t.Helper()
	out := map[string]string{}
	err := filepath.WalkDir(s.home, func(path string, d fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		rel, _ := filepath.Rel(s.home, path)
		if d.IsDir() {
			out[rel+"/"] = ""
			return nil
		}
		data, err := os.ReadFile(path)
		out[rel] = string(data)
		return err
	})
	if err != nil {
		s.t.Fatal(err)
	}
	return out
}

func (s *sandbox) settings() string { return filepath.Join(s.home, ".claude", "settings.json") }

// creatorDir is config.Dir() inside the sandbox: os.UserConfigDir follows XDG_CONFIG_HOME on
// Linux but is always ~/Library/Application Support on macOS.
func (s *sandbox) creatorDir() string {
	if runtime.GOOS == "darwin" {
		return filepath.Join(s.home, "Library", "Application Support", "PathCreators")
	}
	return filepath.Join(s.home, ".config", "pathcreators")
}

func mustContain(t *testing.T, what, text string, wants ...string) {
	t.Helper()
	for _, w := range wants {
		if !strings.Contains(text, w) {
			t.Errorf("%s lacks %q", what, w)
		}
	}
}

func compactJSON(t *testing.T, data []byte) string {
	t.Helper()
	var buf bytes.Buffer
	if err := json.Compact(&buf, data); err != nil {
		t.Fatalf("not JSON: %v\n%s", err, data)
	}
	return buf.String()
}

func TestDemoBreakDoctorRepairUninstall(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("the demo sandbox uses a shell script as the fake Claude Code")
	}
	if testing.Short() {
		t.Skip("builds the creator program")
	}
	srv := newDemoServer(t)
	box := newSandbox(t, srv.api.URL)

	// The builder already uses Claude Code, with settings of their own.
	original := `{
  "model": "claude-sonnet-4-5",
  "env": {
    "DISABLE_TELEMETRY": "1"
  },
  "statusLine": {
    "type": "command",
    "command": "echo mine && date"
  }
}
`
	if err := os.WriteFile(box.settings(), []byte(original), 0o600); err != nil {
		t.Fatal(err)
	}
	before := box.snapshot()
	box.install()

	// 1. Setup lists its planned changes first, then makes them.
	code, out := box.run("setup", "--yes")
	if code != 0 {
		t.Fatalf("setup failed")
	}
	mustContain(t, "setup", out, "Setup will make these changes:", "Would do: Point Claude Code at the PathCreators AI gateway",
		"set apiKeyHelper to: "+box.creator+" token", "set env.ANTHROPIC_BASE_URL to: "+srv.gateway.URL,
		"Would do: Sign this computer in", "WDJB-MJHT", "Signed in as Maya", "Your computer is ready.")
	if strings.Index(out, "Would do:") > strings.Index(out, "Doing:") {
		t.Error("setup changed something before listing its plan")
	}
	healthy, _ := os.ReadFile(box.settings())

	// A re-run on a healthy setup reports healthy and changes nothing (INS-08).
	code, out = box.run("setup", "--yes")
	mustContain(t, "re-run", out, "Everything was already set up. Nothing was changed.")
	if again, _ := os.ReadFile(box.settings()); code != 0 || string(again) != string(healthy) {
		t.Fatalf("a healthy re-run changed settings.json")
	}
	if code, out = box.run("doctor"); code != 0 {
		t.Fatalf("doctor on a healthy setup should pass")
	}
	mustContain(t, "healthy doctor", out, "[ OK ] PathCreators sign-in", "[ OK ] AI gateway: Reachable", "[ OK ] Claude Code settings",
		"[ OK ] Claude Code: Claude Code 2.1.332", "[SKIP] Team AI quota")

	// 2. Break the config: settings.json edited by hand, and the sign-in lost.
	broken := strings.Replace(string(healthy), box.creator+" token", "/old/place/creator token", 1)
	broken = strings.Replace(broken, srv.gateway.URL, "https://wrong.example", 1)
	if broken == string(healthy) {
		t.Fatal("the test didn't break anything")
	}
	if err := os.WriteFile(box.settings(), []byte(broken), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(filepath.Join(box.creatorDir(), "credentials.json")); err != nil {
		t.Fatal(err)
	}

	// Doctor reports the problem, with the fix.
	code, out = box.run("doctor")
	if code != 1 {
		t.Fatalf("doctor should fail on a broken setup")
	}
	mustContain(t, "doctor on a broken setup", out,
		"[FAIL] PathCreators sign-in: This computer isn't signed in",
		"[FAIL] Claude Code settings", "/old/place/creator", "is https://wrong.example, not the PathCreators gateway "+srv.gateway.URL,
		`How to fix: Run "creator setup" to repair it`)
	code, out = box.run("doctor", "--json")
	var rep struct {
		Overall string `json:"overall"`
		Version string `json:"creator_version"`
		Checks  []struct{ ID, Status string }
	}
	if err := json.Unmarshal([]byte(out), &rep); err != nil || code != 1 || rep.Overall != "fail" || rep.Version == "" {
		t.Fatalf("doctor --json: %v %+v", err, rep)
	}
	statuses := map[string]string{}
	for _, c := range rep.Checks {
		statuses[c.ID] = c.Status
	}
	for id, want := range map[string]string{"signin": "fail", "claude-settings": "fail", "claude-code": "ok", "quota": "skip", "keychain": "ok", "anthropic-credentials": "ok"} {
		if statuses[id] != want {
			t.Errorf("doctor --json: %s is %q, want %q", id, statuses[id], want)
		}
	}

	// 3. Setup again repairs it, and nothing is duplicated.
	code, out = box.run("setup", "--repair", "--yes")
	if code != 0 {
		t.Fatalf("repair failed")
	}
	mustContain(t, "repair", out, "Repair: checking each part of your setup", "Doing: Point Claude Code", "Doing: Sign this computer in", "Repaired.")
	if repaired, _ := os.ReadFile(box.settings()); string(repaired) != string(healthy) {
		t.Fatalf("repaired settings differ from the healthy ones:\n%s\nwant:\n%s", repaired, healthy)
	}
	if code, _ = box.run("doctor"); code != 0 {
		t.Fatalf("doctor after repair should pass")
	}

	// 4. Uninstall: nothing of ours is left, the builder's own settings are intact.
	code, out = box.run("uninstall", "--dry-run")
	mustContain(t, "uninstall --dry-run", out, "Uninstall will remove:", "your PathCreators sign-in for "+srv.api.URL,
		"Would undo: Point Claude Code", "the creator program "+box.creator, "It keeps Claude Code", "Dry run: nothing was removed.")
	if code != 0 {
		t.Fatal("dry run failed")
	}
	if _, err := os.Stat(box.creator); err != nil {
		t.Fatal("a dry run removed creator")
	}
	code, out = box.run("uninstall", "--yes")
	if code != 0 {
		t.Fatalf("uninstall failed")
	}
	mustContain(t, "uninstall", out, "Removed: your PathCreators sign-in", "PathCreators was removed from this computer.", "Claude Code is still installed")
	srv.mu.Lock()
	last := srv.issued[len(srv.issued)-1]
	revoked := srv.revoked[last]
	srv.mu.Unlock()
	if !revoked {
		t.Error("uninstall didn't end the sign-in on the server")
	}

	after := box.snapshot()
	if got, want := compactJSON(t, []byte(after[".claude/settings.json"])), compactJSON(t, []byte(original)); got != want {
		t.Errorf("Claude Code settings after uninstall:\n%s\nwant (the builder's own, in order):\n%s", got, want)
	}
	delete(after, ".claude/settings.json")
	delete(before, ".claude/settings.json")
	// Claude Code's own state file stays (the real one keeps far more in it), without
	// PathCreators' design server.
	if state, ok := after[".claude/.claude.json"]; ok {
		if got := compactJSON(t, []byte(state)); got != `{"mcpServers":{}}` {
			t.Errorf("Claude Code's MCP servers after uninstall: %s", got)
		}
		delete(after, ".claude/.claude.json")
	}
	var diff []string
	for path := range after {
		if _, ok := before[path]; !ok {
			diff = append(diff, "left behind: "+path)
		}
	}
	for path, content := range before {
		if got, ok := after[path]; !ok || got != content {
			diff = append(diff, "changed or removed: "+path)
		}
	}
	sort.Strings(diff)
	if len(diff) > 0 {
		t.Errorf("uninstall didn't leave the home folder as it was:\n  %s", strings.Join(diff, "\n  "))
	}
}
