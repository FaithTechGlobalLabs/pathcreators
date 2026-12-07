package steps

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
)

const testGateway = "https://gateway.pathcreators.example.org"

type fakeRun struct {
	calls [][]string
	onRun func(name string, args []string)
}

func (f *fakeRun) run(_ context.Context, name string, args ...string) ([]byte, error) {
	f.calls = append(f.calls, append([]string{name}, args...))
	if f.onRun != nil {
		f.onRun(name, args)
	}
	return []byte("ok"), nil
}

func testMachine(t *testing.T) (*machine, *fakeRun) {
	t.Helper()
	// A machine with no symlinks in its folders. macOS's temp dir is one (/var is
	// /private/var), which would give the plugin step a second read rule;
	// TestSkillsRulesNameThePathClaudeSeesAndTheRealOne covers that case on every OS.
	root, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	run := &fakeRun{}
	return &machine{
		home:       filepath.Join(root, "home"),
		claudeDir:  filepath.Join(root, "home", ".claude"),
		creatorDir: filepath.Join(root, "creator"),
		goos:       "linux",
		lookPath:   func(string) (string, error) { return "", errors.New("not found") },
		run:        run.run,
		executable: func() (string, error) { return "/opt/path creators/bin/creator", nil },
		getenv:     func(string) string { return "" },
		tempDir:    filepath.Join(root, "tmp"),
	}, run
}

// withGateway answers like the server; set gw.err to make it unreachable.
type gatewayStub struct {
	url string
	err error
}

func (g *gatewayStub) find(context.Context, *machine) (gatewayTarget, error) {
	if g.err != nil {
		return gatewayTarget{}, g.err
	}
	return gatewayTarget{url: g.url}, nil
}

func settingsStep(m *machine) (*claudeSettings, *gatewayStub) {
	g := &gatewayStub{url: testGateway}
	return &claudeSettings{m: m, gateway: g.find}, g
}

func captureNotes(t *testing.T) *bytes.Buffer {
	t.Helper()
	var buf bytes.Buffer
	Configure(Options{Out: &buf})
	t.Cleanup(func() { Configure(Options{}) })
	return &buf
}

func settingsFile(m *machine) string { return filepath.Join(m.claudeDir, "settings.json") }

func writeRaw(t *testing.T, path, text string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(text), 0o644); err != nil {
		t.Fatal(err)
	}
}

func readMap(t *testing.T, path string) map[string]any {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var out map[string]any
	if err := json.Unmarshal(data, &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func undoAll(t *testing.T, steps ...framework.Step) {
	t.Helper()
	if _, err := framework.UndoAll(context.Background(), steps, framework.Options{}); err != nil {
		t.Fatal(err)
	}
}

func TestStepsAreRegisteredInOrder(t *testing.T) {
	var ids []string
	for _, s := range framework.All() {
		ids = append(ids, s.ID())
	}
	if got := strings.Join(ids, ","); !strings.Contains(got, "claude-code,claude-settings") {
		t.Fatalf("steps = %s", got)
	}
}

func TestFreshComputerApplyThenUndoOffline(t *testing.T) {
	ctx := context.Background()
	m, _ := testMachine(t)
	s, gw := settingsStep(m)
	if done, err := s.Check(ctx); err != nil || done {
		t.Fatalf("Check before = %v, %v", done, err)
	}
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	got := readMap(t, settingsFile(m))
	want := `{"apiKeyHelper":"'/opt/path creators/bin/creator' token","env":{"ANTHROPIC_BASE_URL":"` + testGateway + `"}}`
	if mustJSON(got) != want {
		t.Fatalf("settings = %s", mustJSON(got))
	}
	if info, _ := os.Stat(settingsFile(m)); info.Mode().Perm() != 0o600 {
		t.Fatalf("mode = %v", info.Mode().Perm())
	}
	if done, err := s.Check(ctx); err != nil || !done {
		t.Fatalf("Check after = %v, %v", done, err)
	}
	gw.err = errors.New("no internet") // undo needs no server
	undoAll(t, s)
	if _, err := os.Stat(settingsFile(m)); !os.IsNotExist(err) {
		t.Fatalf("undo should remove the file setup created (stat: %v)", err)
	}
	if _, err := os.Stat(filepath.Join(m.creatorDir, stateFile)); !os.IsNotExist(err) {
		t.Fatal("undo should clear the record")
	}
	undoAll(t, s) // twice is fine
}

func TestUndoRestoresFromTheRecordEvenIfTheGatewayMoved(t *testing.T) {
	m, _ := testMachine(t)
	s, gw := settingsStep(m)
	writeRaw(t, settingsFile(m), `{"model": "claude-sonnet-4-5"}`)
	if err := s.Apply(context.Background()); err != nil {
		t.Fatal(err)
	}
	gw.url = "https://gateway2.pathcreators.example.org" // Check would now say "not done"
	undoAll(t, s)
	if got := mustJSON(readMap(t, settingsFile(m))); got != `{"model":"claude-sonnet-4-5"}` {
		t.Fatalf("after undo = %s", got)
	}
}

func TestUndoLeavesAndReportsWhatTheBuilderChanged(t *testing.T) {
	notes := captureNotes(t)
	m, _ := testMachine(t)
	s, gw := settingsStep(m)
	if err := s.Apply(context.Background()); err != nil {
		t.Fatal(err)
	}
	text, _ := os.ReadFile(settingsFile(m))
	writeRaw(t, settingsFile(m), strings.Replace(string(text), "token\"", "token --verbose\"", 1))
	gw.err = errors.New("server unreachable")
	undoAll(t, s)
	got := readMap(t, settingsFile(m))
	if !strings.HasSuffix(got["apiKeyHelper"].(string), "token --verbose") {
		t.Fatalf("undo overwrote the builder's value: %v", got)
	}
	if _, ok := got["env"]; ok {
		t.Fatalf("undo left ANTHROPIC_BASE_URL behind: %v", got)
	}
	if !strings.Contains(notes.String(), "Left apiKeyHelper as it is") {
		t.Fatalf("undo didn't say so: %q", notes.String())
	}
}

func TestOrderEscapesAndEverythingElseAreKept(t *testing.T) {
	m, _ := testMachine(t)
	s, _ := settingsStep(m)
	original := `{
  "statusLine": {"type": "command", "command": "a && b <c>"},
  "apiKeyHelper": "my-own-helper",
  "env": {"DISABLE_TELEMETRY": "1"},
  "model": "claude-sonnet-4-5"
}`
	writeRaw(t, settingsFile(m), original)
	if err := s.Apply(context.Background()); err != nil {
		t.Fatal(err)
	}
	text, _ := os.ReadFile(settingsFile(m))
	order := []string{`"statusLine"`, `"apiKeyHelper"`, `"env"`, `"DISABLE_TELEMETRY"`, `"ANTHROPIC_BASE_URL"`, `"model"`}
	last := -1
	for _, key := range order {
		i := strings.Index(string(text), key)
		if i <= last {
			t.Fatalf("key order changed (%s):\n%s", key, text)
		}
		last = i
	}
	if !strings.Contains(string(text), `"a && b <c>"`) {
		t.Fatalf("& < > were escaped:\n%s", text)
	}
	got := readMap(t, settingsFile(m))
	for _, forbidden := range []string{"forceLoginMethod", "forceLoginOrgUUID", "allowedProviders", "apiKey"} {
		if _, ok := got[forbidden]; ok {
			t.Fatalf("setup wrote %s (ADR-009)", forbidden)
		}
	}
	undoAll(t, s)
	if after, before := mustJSON(readMap(t, settingsFile(m))), mustJSON(jsonOf(t, original)); after != before {
		t.Fatalf("after undo = %s, want %s", after, before)
	}
}

func TestRerunKeepsTheBuildersLaterValueForUndo(t *testing.T) {
	m, _ := testMachine(t)
	s, _ := settingsStep(m)
	ctx := context.Background()
	writeRaw(t, settingsFile(m), `{"apiKeyHelper": "orig"}`)
	if err := s.Apply(ctx); err != nil { // orig -> setup
		t.Fatal(err)
	}
	settings := readMap(t, settingsFile(m))
	settings["apiKeyHelper"] = "later" // the builder changes it
	data, _ := json.Marshal(settings)
	writeRaw(t, settingsFile(m), string(data))
	if err := s.Apply(ctx); err != nil { // setup again
		t.Fatal(err)
	}
	undoAll(t, s)
	if got := readMap(t, settingsFile(m))["apiKeyHelper"]; got != "later" {
		t.Fatalf("undo restored %v, want the builder's later value", got)
	}
}

func TestSymlinkedSettingsFileKeepsItsLink(t *testing.T) {
	m, _ := testMachine(t)
	s, _ := settingsStep(m)
	target := filepath.Join(m.home, "dotfiles", "claude", "settings.json")
	writeRaw(t, target, `{"model": "claude-sonnet-4-5"}`)
	if err := os.MkdirAll(m.claudeDir, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join("..", "dotfiles", "claude", "settings.json"), settingsFile(m)); err != nil {
		t.Fatal(err)
	}
	lines, err := s.Preview(context.Background())
	if err != nil || !strings.Contains(strings.Join(lines, "\n"), "settings.json is a link") {
		t.Fatalf("preview = %v, %v", lines, err)
	}
	if err := s.Apply(context.Background()); err != nil {
		t.Fatal(err)
	}
	if info, _ := os.Lstat(settingsFile(m)); info.Mode()&os.ModeSymlink == 0 {
		t.Fatal("the link was replaced by a file")
	}
	if readMap(t, target)["apiKeyHelper"] == nil {
		t.Fatal("the link's target wasn't updated")
	}
	undoAll(t, s)
	if got := mustJSON(readMap(t, target)); got != `{"model":"claude-sonnet-4-5"}` {
		t.Fatalf("target after undo = %s", got)
	}
	if info, _ := os.Lstat(settingsFile(m)); info.Mode()&os.ModeSymlink == 0 {
		t.Fatal("undo replaced the link")
	}
}

func TestKeysThatWouldOverrideTheTokenAreShownRemovedAndRestored(t *testing.T) {
	notes := captureNotes(t)
	m, _ := testMachine(t)
	m.getenv = func(k string) string {
		if k == "ANTHROPIC_AUTH_TOKEN" {
			return "set-in-shell"
		}
		return ""
	}
	s, _ := settingsStep(m)
	writeRaw(t, settingsFile(m), `{"env": {"ANTHROPIC_API_KEY": "sk-test-not-real", "OTHER": "1"}}`)
	lines, err := s.Preview(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	preview := strings.Join(lines, "\n")
	for _, want := range []string{"remove env.ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN is set in your shell", "set env.ANTHROPIC_BASE_URL to: " + testGateway} {
		if !strings.Contains(preview, want) {
			t.Fatalf("preview misses %q:\n%s", want, preview)
		}
	}
	if err := s.Apply(context.Background()); err != nil {
		t.Fatal(err)
	}
	env := readMap(t, settingsFile(m))["env"].(map[string]any)
	if _, ok := env["ANTHROPIC_API_KEY"]; ok || env["OTHER"] != "1" {
		t.Fatalf("env = %v", env)
	}
	if !strings.Contains(notes.String(), "ANTHROPIC_AUTH_TOKEN is set in your shell") {
		t.Fatalf("apply didn't warn: %q", notes.String())
	}
	undoAll(t, s)
	if got := mustJSON(readMap(t, settingsFile(m))); got != `{"env":{"ANTHROPIC_API_KEY":"sk-test-not-real","OTHER":"1"}}` {
		t.Fatalf("after undo = %s", got)
	}
}

func TestNullEnvAndBrokenFiles(t *testing.T) {
	m, _ := testMachine(t)
	s, _ := settingsStep(m)
	writeRaw(t, settingsFile(m), `{"env": null}`)
	if err := s.Apply(context.Background()); err != nil {
		t.Fatalf("env: null: %v", err)
	}
	writeRaw(t, settingsFile(m), "{not json")
	if err := s.Apply(context.Background()); err == nil || !strings.Contains(err.Error(), "isn't valid JSON") {
		t.Fatalf("Apply error = %v", err)
	}
	if data, _ := os.ReadFile(settingsFile(m)); string(data) != "{not json" {
		t.Fatalf("broken file changed: %q", data)
	}
}

func TestCreatorPath(t *testing.T) {
	m, _ := testMachine(t)
	m.goos = "windows"
	m.executable = func() (string, error) { return `C:\Program Files\PathCreators\creator.exe`, nil }
	s, _ := settingsStep(m)
	lines, err := s.Preview(context.Background())
	if err != nil || !strings.Contains(strings.Join(lines, "\n"), `"C:\Program Files\PathCreators\creator.exe" token`) {
		t.Fatalf("windows quoting: %v, %v", lines, err)
	}
	m.goos = "linux"
	m.executable = func() (string, error) { return "/tmp/go-build123/b001/exe/creator", nil }
	if _, err := s.Preview(context.Background()); err == nil || !strings.Contains(err.Error(), "go run") {
		t.Fatalf("go run build: %v", err)
	}
	m.executable = func() (string, error) { return filepath.Join(m.tempDir, "creator"), nil }
	lines, err = s.Preview(context.Background())
	if err != nil || !strings.Contains(strings.Join(lines, "\n"), "temporary folder") {
		t.Fatalf("temp copy: %v, %v", lines, err)
	}
}

func TestDryRunChangesNothingAndShowsTheInstallSteps(t *testing.T) {
	m, run := testMachine(t)
	s, _ := settingsStep(m)
	steps := []framework.Step{&installClaude{m: m}, s}
	var out bytes.Buffer
	if _, err := framework.Run(context.Background(), steps, framework.Options{DryRun: true, Out: &out}); err != nil {
		t.Fatal(err)
	}
	for _, line := range []string{"Claude Code isn't installed yet", "creator setup --install-claude-code", ClaudeDocsURL, "set apiKeyHelper to:"} {
		if !strings.Contains(out.String(), line) {
			t.Fatalf("preview misses %q:\n%s", line, out.String())
		}
	}
	if _, err := os.Stat(m.claudeDir); !os.IsNotExist(err) || len(run.calls) != 0 {
		t.Fatalf("dry run changed something (calls %v)", run.calls)
	}
}

func TestMissingClaudeCodeIsNotInstalledWithoutAsking(t *testing.T) {
	m, run := testMachine(t)
	err := (&installClaude{m: m}).Apply(context.Background())
	if err == nil || !strings.Contains(err.Error(), "curl -fsSL https://claude.ai/install.sh | bash") || !strings.Contains(err.Error(), ClaudeDocsURL) {
		t.Fatalf("error = %v", err)
	}
	if len(run.calls) != 0 {
		t.Fatalf("ran %v without --install-claude-code", run.calls)
	}
}

func TestInstallWhenAskedSaysWhatItRunsAndUndoKeepsIt(t *testing.T) {
	notes := captureNotes(t)
	Configure(Options{InstallClaudeCode: true, Out: notes})
	m, run := testMachine(t)
	s := &installClaude{m: m}
	claude := filepath.Join(m.home, ".local", "bin", "claude")
	run.onRun = func(name string, _ []string) {
		if name == "bash" {
			writeRaw(t, claude, "#!/bin/sh\n")
		}
	}
	if err := s.Apply(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got := strings.Join(run.calls[0], " "); got != "bash -c curl -fsSL https://claude.ai/install.sh | bash" {
		t.Fatalf("ran %q", got)
	}
	if !strings.Contains(notes.String(), "Running Anthropic's official Claude Code installer") {
		t.Fatalf("didn't say what it ran: %q", notes.String())
	}
	undoAll(t, s)
	if _, err := os.Stat(claude); err != nil {
		t.Fatal("undo must keep Claude Code installed")
	}
	if found, _ := s.HasRecord(context.Background()); found {
		t.Fatal("undo should forget the install")
	}
}

func TestWindowsInstallerNeverBypassesTheExecutionPolicy(t *testing.T) {
	typed, argv := claudeInstaller("windows")
	joined := strings.Join(argv, " ")
	if strings.Contains(joined, "Bypass") || !strings.Contains(joined, typed) || typed != "irm https://claude.ai/install.ps1 | iex" {
		t.Fatalf("windows installer = %q", joined)
	}
}

func TestInstalledButBrokenClaudeIsNotReinstalled(t *testing.T) {
	m, run := testMachine(t)
	m.lookPath = func(string) (string, error) { return "/usr/local/bin/claude", nil }
	if done, err := (&installClaude{m: m}).Check(context.Background()); err != nil || !done {
		t.Fatalf("Check = %v, %v", done, err)
	}
	if len(run.calls) != 0 {
		t.Fatalf("Check ran %v", run.calls)
	}
}

func TestGatewayMustBelongToTheServer(t *testing.T) {
	cases := []struct {
		server, gateway, want string
	}{
		{"https://pathcreators.faithtech.com", "https://gateway.pathcreators.faithtech.com", "https://gateway.pathcreators.faithtech.com"},
		{"https://faithtech.com", "https://gateway.faithtech.com", "https://gateway.faithtech.com"},
		// R-01: exactly gateway.<server host>, no other name in the zone.
		{"https://pathcreators.faithtech.com", "https://ai.faithtech.com/", ""},
		{"https://pathcreators.faithtech.com", "https://gateway.faithtech.com", ""},
		{"https://pathcreators.faithtech.com", "https://relay.ev1.apps.pathcreators.faithtech.com", ""},
		{"https://pathcreators.faithtech.com", "https://x.gateway.pathcreators.faithtech.com", ""},
		{"http://127.0.0.1:58173", "http://127.0.0.1:59210", "http://127.0.0.1:59210"},
		{"https://pathcreators.faithtech.com", "https://gateway.evil.example", ""},
		{"https://faithtech.com", "https://evil.com", ""},                          // parent would be "com"
		{"https://pathcreators.faithtech.com", "http://gateway.faithtech.com", ""}, // not https
		{"https://pathcreators.faithtech.com", "http://127.0.0.1:59210", ""},       // loopback for a remote server
		{"http://127.0.0.1:58173", "https://gateway.example.org", ""},              // remote for a local server
		{"https://pathcreators.faithtech.com", "https://user@gateway.faithtech.com", ""},
	}
	for _, tc := range cases {
		got, err := checkGateway(tc.server, tc.gateway)
		if tc.want == "" {
			if err == nil {
				t.Errorf("%s → %s accepted", tc.server, tc.gateway)
			} else if !strings.Contains(err.Error(), "won't send your sign-in there") {
				t.Errorf("unclear message: %v", err)
			}
			continue
		}
		if err != nil || got != tc.want {
			t.Errorf("%s → %s = %q, %v", tc.server, tc.gateway, got, err)
		}
	}
}

func TestGatewayFromTheServerAndTheLocalOverride(t *testing.T) {
	ctx := context.Background()
	answer, status := `{"base_url": "http://127.0.0.1:59210"}`, http.StatusOK
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/gateway/client-config" {
			http.NotFound(w, r)
			return
		}
		w.WriteHeader(status)
		_, _ = w.Write([]byte(answer))
	}))
	defer srv.Close()
	m, _ := testMachine(t)
	if err := config.Save(m.creatorDir, config.Settings{Server: srv.URL}); err != nil {
		t.Fatal(err)
	}
	t.Setenv(config.EnvServer, "")
	if got, err := findGateway(ctx, m); err != nil || got.url != "http://127.0.0.1:59210" || got.override {
		t.Fatalf("gateway = %+v, %v", got, err)
	}
	answer = `{"base_url": "https://gateway.evil.example"}`
	if _, err := findGateway(ctx, m); err == nil {
		t.Fatal("accepted a gateway outside the server's zone")
	}
	status = http.StatusServiceUnavailable
	if _, err := findGateway(ctx, m); err == nil || !strings.Contains(err.Error(), "HTTP 503") {
		t.Fatalf("error = %v", err)
	}
	if _, err := SetGatewayOverride(m.creatorDir, "http://gateway.example.org"); err == nil {
		t.Fatal("override accepted plain http off this computer")
	}
	if _, err := SetGatewayOverride(m.creatorDir, "https://gw.dev.example.org/"); err != nil {
		t.Fatal(err)
	}
	if got, err := findGateway(ctx, m); err != nil || got.url != "https://gw.dev.example.org" || !got.override {
		t.Fatalf("override = %+v, %v", got, err)
	}
	// R-03: a release build checks a saved override again before using it.
	savedDev, savedDefault := config.DevBuild, config.DefaultServer
	config.DevBuild = func() bool { return false }
	config.DefaultServer = "https://pathcreators.faithtech.com"
	if _, err := findGateway(ctx, m); err == nil || !strings.Contains(err.Error(), "creator config gateway --clear") {
		t.Fatalf("a saved relay was used by a release build: %v", err)
	}
	config.DevBuild, config.DefaultServer = savedDev, savedDefault
	if _, err := SetGatewayOverride(m.creatorDir, ""); err != nil {
		t.Fatal(err)
	}
	if v, _ := GatewayOverride(m.creatorDir); v != "" {
		t.Fatalf("override not cleared: %q", v)
	}
}

func TestRecordsAreKeptPerStep(t *testing.T) {
	dir := t.TempDir()
	if err := saveRecord(dir, "a", map[string]int{"x": 1}); err != nil {
		t.Fatal(err)
	}
	if err := saveRecord(dir, "future-step", map[string]bool{"y": true}); err != nil {
		t.Fatal(err)
	}
	if err := saveRecord(dir, "a", nil); err != nil {
		t.Fatal(err)
	}
	var got map[string]bool
	if found, err := loadRecord(dir, "future-step", &got); err != nil || !found || !got["y"] {
		t.Fatalf("other step's record lost: %v %v %v", found, err, got)
	}
	if err := saveRecord(dir, "future-step", nil); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(dir, stateFile)); !os.IsNotExist(err) {
		t.Fatal("empty record file left behind")
	}
}

func jsonOf(t *testing.T, text string) map[string]any {
	t.Helper()
	var out map[string]any
	if err := json.Unmarshal([]byte(text), &out); err != nil {
		t.Fatal(err)
	}
	return out
}

func mustJSON(v any) string {
	data, _ := json.Marshal(v)
	return string(data)
}
