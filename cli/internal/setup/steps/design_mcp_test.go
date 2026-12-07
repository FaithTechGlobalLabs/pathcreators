package steps

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
)

// fakeClaudeMCP plays "claude mcp add-json / remove --scope user" on the machine's
// .claude.json, the way Claude Code does (add-json refuses a name that exists).
func fakeClaudeMCP(t *testing.T, m *machine, run *fakeRun) {
	t.Helper()
	m.lookPath = func(name string) (string, error) {
		if name == "claude" {
			return "/usr/local/bin/claude", nil
		}
		return "", errors.New("not found")
	}
	run.onRun = func(name string, args []string) {
		if name != "/usr/local/bin/claude" || len(args) < 5 || args[0] != "mcp" || args[2] != "--scope" || args[3] != "user" {
			t.Fatalf("unexpected command %s %v", name, args)
		}
		config := map[string]any{}
		path := claudeJSON(m)
		if data, err := os.ReadFile(path); err == nil {
			if err := json.Unmarshal(data, &config); err != nil {
				t.Fatal(err)
			}
		}
		servers, _ := config["mcpServers"].(map[string]any)
		if servers == nil {
			servers = map[string]any{}
		}
		switch args[1] {
		case "add-json":
			if _, exists := servers[args[4]]; exists {
				t.Fatalf("add-json over an existing server %q", args[4])
			}
			var entry any
			if err := json.Unmarshal([]byte(args[5]), &entry); err != nil {
				t.Fatalf("add-json got invalid JSON: %v", err)
			}
			servers[args[4]] = entry
		case "remove":
			delete(servers, args[4])
		default:
			t.Fatalf("unexpected claude mcp %s", args[1])
		}
		config["mcpServers"] = servers
		data, _ := json.MarshalIndent(config, "", "  ")
		writeRaw(t, path, string(data))
	}
}

func designStep(m *machine) *designMCP {
	g := &gatewayStub{url: testGateway}
	return &designMCP{m: m, gateway: g.find}
}

func entry(t *testing.T, m *machine) map[string]any {
	t.Helper()
	raw, err := registeredDesign(m)
	if err != nil {
		t.Fatal(err)
	}
	if raw == nil {
		return nil
	}
	var got map[string]any
	if err := json.Unmarshal(raw, &got); err != nil {
		t.Fatal(err)
	}
	return got
}

func TestDesignMCPRegistersTheGatewayWithAHeadersHelper(t *testing.T) {
	m, run := testMachine(t)
	fakeClaudeMCP(t, m, run)
	s := designStep(m)
	ctx := context.Background()

	if done, err := s.Check(ctx); err != nil || done {
		t.Fatalf("before: done=%v err=%v", done, err)
	}
	lines, err := s.Preview(ctx)
	if err != nil {
		t.Fatal(err)
	}
	preview := strings.Join(lines, "\n")
	for _, want := range []string{"claude mcp add-json --scope user pathcreators ", testGateway + "/design/mcp", "your token is not written into its config"} {
		if !strings.Contains(preview, want) {
			t.Errorf("preview lacks %q:\n%s", want, preview)
		}
	}
	sum, err := framework.Run(ctx, []framework.Step{s}, framework.Options{})
	if err != nil || len(sum.Changed) != 1 {
		t.Fatalf("run: %v %v", sum, err)
	}
	got := entry(t, m)
	want := map[string]any{
		"type":          "http",
		"url":           testGateway + "/design/mcp",
		"headersHelper": "'/opt/path creators/bin/creator' mcp-headers",
	}
	if len(got) != len(want) {
		t.Fatalf("entry %v", got)
	}
	for k, v := range want {
		if got[k] != v {
			t.Errorf("%s = %v, want %v", k, got[k], v)
		}
	}
	if _, ok := got["headers"]; ok {
		t.Error("no fixed headers: the token would be stored in plain text")
	}
	// Idempotent: a second run changes nothing.
	calls := len(run.calls)
	sum, err = framework.Run(ctx, []framework.Step{s}, framework.Options{})
	if err != nil || len(sum.AlreadyDone) != 1 || len(run.calls) != calls {
		t.Fatalf("second run: %v %v (%d calls)", sum, err, len(run.calls)-calls)
	}
	// Undo removes it, offline (no gateway lookup needed).
	s.gateway = (&gatewayStub{err: errors.New("offline")}).find
	if _, err := framework.UndoAll(ctx, []framework.Step{s}, framework.Options{}); err != nil {
		t.Fatal(err)
	}
	if entry(t, m) != nil {
		t.Fatal("undo should remove the server")
	}
	if found, _ := s.HasRecord(ctx); found {
		t.Fatal("undo should clear the record")
	}
}

func TestDesignMCPRepairsDriftAndUsesClaudeConfigDir(t *testing.T) {
	m, run := testMachine(t)
	m.getenv = func(name string) string {
		if name == "CLAUDE_CONFIG_DIR" {
			return m.claudeDir
		}
		return ""
	}
	fakeClaudeMCP(t, m, run)
	s := designStep(m)
	ctx := context.Background()
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	if !strings.HasPrefix(claudeJSON(m), m.claudeDir) {
		t.Fatalf("with CLAUDE_CONFIG_DIR the config is %s", claudeJSON(m))
	}
	// The gateway moved (a new server answer): Check notices, Apply replaces it.
	s.gateway = (&gatewayStub{url: "https://gateway.other.example.org"}).find
	if done, _ := s.Check(ctx); done {
		t.Fatal("drift must be noticed")
	}
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	if got := entry(t, m); got["url"] != "https://gateway.other.example.org/design/mcp" {
		t.Fatalf("not repaired: %v", got)
	}
	if err := s.Undo(ctx); err != nil {
		t.Fatal(err)
	}
	if entry(t, m) != nil {
		t.Fatal("undo after a repair removes PathCreators' server; there was none before")
	}
}

func TestDesignMCPGivesBackTheBuildersOwnServer(t *testing.T) {
	m, run := testMachine(t)
	fakeClaudeMCP(t, m, run)
	own := `{"mcpServers":{"pathcreators":{"type":"http","url":"https://mine.example/mcp"},"other":{"type":"stdio","command":"x"}},"theme":"dark"}`
	writeRaw(t, filepath.Join(m.home, ".claude.json"), own)
	s := designStep(m)
	ctx := context.Background()
	lines, _ := s.Preview(ctx)
	if !strings.Contains(strings.Join(lines, "\n"), "undo puts it back") {
		t.Errorf("the preview must say a server of the builder's is replaced: %v", lines)
	}
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	if got := entry(t, m); got["url"] != testGateway+"/design/mcp" {
		t.Fatalf("not replaced: %v", got)
	}
	if err := s.Undo(ctx); err != nil {
		t.Fatal(err)
	}
	if got := entry(t, m); got["url"] != "https://mine.example/mcp" {
		t.Fatalf("undo should restore the builder's server: %v", got)
	}
	data, _ := os.ReadFile(filepath.Join(m.home, ".claude.json"))
	if !strings.Contains(string(data), `"other"`) || !strings.Contains(string(data), `"theme"`) {
		t.Fatalf("other settings must stay: %s", data)
	}
}

func TestDesignMCPLeavesAServerTheBuilderChangedSince(t *testing.T) {
	m, run := testMachine(t)
	fakeClaudeMCP(t, m, run)
	notes := captureNotes(t)
	s := designStep(m)
	ctx := context.Background()
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	changed := `{"mcpServers":{"pathcreators":{"type":"http","url":"https://edited.example/mcp"}}}`
	writeRaw(t, filepath.Join(m.home, ".claude.json"), changed)
	if err := s.Undo(ctx); err != nil {
		t.Fatal(err)
	}
	if got := entry(t, m); got["url"] != "https://edited.example/mcp" {
		t.Fatalf("an edited server is the builder's: %v", got)
	}
	if !strings.Contains(notes.String(), "changed after setup") {
		t.Errorf("undo should say why: %q", notes.String())
	}
}

func TestDesignMCPUninstallWithoutARecord(t *testing.T) {
	m, run := testMachine(t)
	fakeClaudeMCP(t, m, run)
	s := designStep(m)
	ctx := context.Background()
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	if err := saveRecord(m.creatorDir, designStepID, nil); err != nil { // the record is lost
		t.Fatal(err)
	}
	lines, err := s.Remove(ctx, framework.RemoveOptions{DryRun: true})
	if err != nil || len(lines) != 1 || entry(t, m) == nil {
		t.Fatalf("dry run: %v %v", lines, err)
	}
	if _, err := s.Remove(ctx, framework.RemoveOptions{}); err != nil {
		t.Fatal(err)
	}
	if entry(t, m) != nil {
		t.Fatal("uninstall removes a server that runs creator mcp-headers")
	}
	writeRaw(t, filepath.Join(m.home, ".claude.json"), `{"mcpServers":{"pathcreators":{"type":"http","url":"https://mine.example/mcp"}}}`)
	if lines, _ := s.Remove(ctx, framework.RemoveOptions{}); len(lines) != 0 || entry(t, m) == nil {
		t.Fatal("a server that isn't PathCreators' is never removed")
	}
}

// The server used to be called "pathcreators-design" (E10.S1): setup removes a creator-made
// entry of that name, leaves one the builder made, and uninstall removes the creator's.
func TestDesignMCPRemovesTheOldName(t *testing.T) {
	m, run := testMachine(t)
	fakeClaudeMCP(t, m, run)
	s := designStep(m)
	ctx := context.Background()
	old := `{"mcpServers":{"pathcreators-design":{"type":"http","url":"` + testGateway + `/design/mcp","headersHelper":"/usr/local/bin/creator mcp-headers"}}}`
	writeRaw(t, claudeJSON(m), old)
	lines, err := s.Preview(ctx)
	if err != nil || !strings.Contains(strings.Join(lines, "\n"), `remove the old "pathcreators-design" MCP server`) {
		t.Fatalf("preview: %v %v", lines, err)
	}
	if _, err := framework.Run(ctx, []framework.Step{s}, framework.Options{}); err != nil {
		t.Fatal(err)
	}
	if entry(t, m) == nil {
		t.Fatal("registered under the new name")
	}
	if raw, _ := registeredServer(m, LegacyDesignServerName); raw != nil {
		t.Fatalf("the old creator-made entry is gone, got %s", raw)
	}
	var rec designRecord
	if found, err := loadRecord(m.creatorDir, designStepID, &rec); err != nil || !found || !rec.RemovedLegacy {
		t.Fatalf("record: %+v %v %v", rec, found, err)
	}
	if done, err := s.Check(ctx); err != nil || !done {
		t.Fatalf("after: done=%v err=%v", done, err)
	}

	// The builder's own server of the old name is theirs: left alone, and setup is done.
	mine := `{"type":"http","url":"https://mine.example/mcp"}`
	run.onRun("/usr/local/bin/claude", []string{"mcp", "add-json", "--scope", "user", LegacyDesignServerName, mine})
	if done, err := s.Check(ctx); err != nil || !done {
		t.Fatalf("a builder's own old-name server doesn't count: done=%v err=%v", done, err)
	}

	// Uninstall removes both names when a creator made them.
	writeRaw(t, claudeJSON(m), old)
	if _, err := framework.Run(ctx, []framework.Step{s}, framework.Options{}); err != nil {
		t.Fatal(err)
	}
	writeRaw(t, claudeJSON(m), strings.Replace(string(mustRead(t, claudeJSON(m))), `"mcpServers": {`, `"mcpServers": {"pathcreators-design":{"type":"http","url":"u","headersHelper":"creator mcp-headers"},`, 1))
	removed, err := s.Remove(ctx, framework.RemoveOptions{})
	if err != nil || len(removed) != 2 {
		t.Fatalf("uninstall: %v %v", removed, err)
	}
}

func mustRead(t *testing.T, path string) []byte {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return data
}

func TestDesignMCPNeedsClaudeCode(t *testing.T) {
	m, _ := testMachine(t)
	err := designStep(m).Apply(context.Background())
	if err == nil || !strings.Contains(err.Error(), "needs Claude Code") {
		t.Fatalf("got %v", err)
	}
}

func TestDesignMCPRefusesADamagedClaudeConfig(t *testing.T) {
	m, _ := testMachine(t)
	writeRaw(t, filepath.Join(m.home, ".claude.json"), "{not json")
	if _, err := designStep(m).Check(context.Background()); err == nil || !strings.Contains(err.Error(), "isn't valid JSON") {
		t.Fatalf("got %v", err)
	}
}

func TestIsCreatorDesignServer(t *testing.T) {
	for helper, want := range map[string]bool{
		"/home/maya/.local/bin/creator mcp-headers":       true,
		"'/opt/path creators/bin/creator' mcp-headers":    true,
		`"C:\Users\Maya\AppData\creator.exe" mcp-headers`: true,
		"/home/maya/.local/bin/creator token":             false,
		"/usr/bin/other mcp-headers":                      false,
		"":                                                false,
	} {
		raw, _ := json.Marshal(map[string]string{"type": "http", "url": "u", "headersHelper": helper})
		if got := isCreatorDesignServer(raw); got != want {
			t.Errorf("%q: got %v", helper, got)
		}
	}
}

// With the real Claude Code (when installed): the command line this step runs is one Claude
// Code accepts, and it stores the headersHelper, never a token.
func TestDesignMCPWithTheRealClaudeCode(t *testing.T) {
	claude, err := exec.LookPath("claude")
	if err != nil || os.Getenv("PC_SKIP_CLAUDE_CLI") != "" {
		t.Skip("the Claude Code CLI is not installed (or PC_SKIP_CLAUDE_CLI is set)")
	}
	m, _ := testMachine(t)
	if err := os.MkdirAll(m.claudeDir, 0o700); err != nil {
		t.Fatal(err)
	}
	env := []string{
		"HOME=" + m.home, "CLAUDE_CONFIG_DIR=" + m.claudeDir, "PATH=" + filepath.Dir(claude) + ":/usr/bin:/bin",
		"DISABLE_AUTOUPDATER=1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1",
	}
	m.getenv = func(name string) string {
		if name == "CLAUDE_CONFIG_DIR" {
			return m.claudeDir
		}
		return ""
	}
	m.lookPath = func(string) (string, error) { return claude, nil }
	m.run = func(ctx context.Context, name string, args ...string) ([]byte, error) {
		cmd := exec.CommandContext(ctx, name, args...)
		cmd.Env, cmd.Dir = env, m.home
		return cmd.CombinedOutput()
	}
	s := designStep(m)
	ctx := context.Background()
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	if done, err := s.Check(ctx); err != nil || !done {
		t.Fatalf("after apply: done=%v err=%v", done, err)
	}
	data, _ := os.ReadFile(claudeJSON(m))
	if !strings.Contains(string(data), "mcp-headers") || strings.Contains(string(data), "Bearer") {
		t.Fatalf("stored config: %s", data)
	}
	if err := s.Undo(ctx); err != nil {
		t.Fatal(err)
	}
	if raw, _ := registeredDesign(m); raw != nil {
		t.Fatal("undo should remove it from Claude Code")
	}
}

func TestDesignURLPrefersWhatSetupRegistered(t *testing.T) {
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(home, ".config"))
	t.Setenv("CLAUDE_CONFIG_DIR", "")
	dir, err := config.Dir()
	if err != nil {
		t.Fatal(err)
	}
	if _, err := SetGatewayOverride(dir, "http://127.0.0.1:59990"); err != nil {
		t.Fatal(err)
	}
	ctx := context.Background()
	if got, err := DesignURL(ctx); err != nil || got != "http://127.0.0.1:59990/design/mcp" {
		t.Fatalf("no record: %q %v", got, err)
	}
	wrote, _ := json.Marshal(designServer{Type: "http", URL: "https://gateway.example.org/design/mcp"})
	if err := saveRecord(dir, designStepID, designRecord{Wrote: wrote}); err != nil {
		t.Fatal(err)
	}
	if got, _ := DesignURL(ctx); got != "https://gateway.example.org/design/mcp" {
		t.Fatalf("with a record: %q", got)
	}
	if !SameDesignURL("https://g.example/design/mcp/", "https://g.example/design/mcp") || SameDesignURL("https://g.example/design/mcp", "https://h.example/design/mcp") {
		t.Fatal("SameDesignURL")
	}
}
