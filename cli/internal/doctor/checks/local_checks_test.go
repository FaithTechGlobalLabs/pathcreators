package checks

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
)

const (
	wantHelper  = "/home/maya/.local/bin/creator token"
	wantGateway = "https://gateway.pc.example"
)

func healthy() steps.ClaudeSettingsReport {
	return steps.ClaudeSettingsReport{
		File: "/home/maya/.claude/settings.json", Exists: true,
		Helper: wantHelper, HelperIsCreator: true, WantHelper: wantHelper,
		BaseURL: wantGateway, WantBaseURL: wantGateway, WantFrom: "server",
	}
}

func TestClaudeSettingsCheck(t *testing.T) {
	type edit func(*steps.ClaudeSettingsReport)
	cases := []struct {
		name   string
		edit   edit
		status framework.Status
		text   []string
	}{
		{"healthy", func(*steps.ClaudeSettingsReport) {}, framework.OK, []string{"uses the PathCreators gateway"}},
		{"no file", func(r *steps.ClaudeSettingsReport) { r.Exists = false }, framework.Fail, []string{"isn't set up"}},
		{"broken JSON", func(r *steps.ClaudeSettingsReport) { r.ReadErr = errors.New("isn't valid JSON") }, framework.Fail, []string{"can't be read"}},
		{"helper missing", func(r *steps.ClaudeSettingsReport) { r.Helper, r.HelperIsCreator = "", false }, framework.Fail, []string{"apiKeyHelper is missing"}},
		{"helper of another program", func(r *steps.ClaudeSettingsReport) { r.Helper, r.HelperIsCreator = "echo sk-ant-secret", false }, framework.Fail, []string{"runs another program"}},
		{"stale creator", func(r *steps.ClaudeSettingsReport) { r.Helper = "/old/place/creator token" }, framework.Fail, []string{"/old/place/creator", "isn't this one"}},
		{"wrong base URL", func(r *steps.ClaudeSettingsReport) { r.BaseURL = "https://api.anthropic.com" }, framework.Fail, []string{"is https://api.anthropic.com, not the PathCreators gateway"}},
		{"credentials in the address", func(r *steps.ClaudeSettingsReport) { r.BaseURL = "https://user:sk-ant-secret@proxy.example" }, framework.Fail, []string{"https://***@proxy.example"}},
		{"secret in the query", func(r *steps.ClaudeSettingsReport) {
			r.BaseURL = "https://proxy.example/v1?key=sk-ant-secret#sk-ant-secret"
		}, framework.Fail, []string{"https://proxy.example/v1?***#***"}},
		{"stale creator with extra arguments", func(r *steps.ClaudeSettingsReport) { r.Helper = "/old/creator token --key sk-ant-secret" }, framework.Fail, []string{"(/old/creator token ***)"}},
		{"control characters in names", func(r *steps.ClaudeSettingsReport) {
			r.File = "/home/maya/\x1b[31m.claude/settings.json"
			r.BaseURL = ""
		}, framework.Fail, []string{"In /home/maya/[31m.claude/settings.json"}},
		{"both", func(r *steps.ClaudeSettingsReport) { r.BaseURL = ""; r.Overriding = []string{"env.ANTHROPIC_API_KEY"} }, framework.Fail, []string{"ANTHROPIC_BASE_URL is missing", "env.ANTHROPIC_API_KEY is in the settings"}},
		{"offline, from the record", func(r *steps.ClaudeSettingsReport) { r.WantFrom = "record" }, framework.OK, []string{"setup's record"}},
		{"offline, no record", func(r *steps.ClaudeSettingsReport) { r.WantBaseURL, r.GatewayErr = "", errors.New("no internet") }, framework.Warn, []string{"couldn't confirm"}},
	}
	for _, c := range cases {
		rep := healthy()
		c.edit(&rep)
		res := claudeSettingsCheck{inspect: func(context.Context) (steps.ClaudeSettingsReport, error) { return rep, nil }}.Run(context.Background())
		if res.Status != c.status {
			t.Errorf("%s: status %v: %q", c.name, res.Status, res.Message)
		}
		for _, want := range c.text {
			if !strings.Contains(res.Message, want) {
				t.Errorf("%s: %q lacks %q", c.name, res.Message, want)
			}
		}
		if strings.Contains(res.Message, "\x1b") {
			t.Errorf("%s: a control character reached the output", c.name)
		}
		if strings.Contains(res.Message, "sk-ant-secret") {
			t.Errorf("%s: printed another program's apiKeyHelper", c.name)
		}
		if res.Status == framework.Fail && !strings.Contains(res.Fix, "creator setup") {
			t.Errorf("%s: Fix should point at creator setup: %q", c.name, res.Fix)
		}
	}
}

func TestAnthropicEnvCheck(t *testing.T) {
	env := func(kv map[string]string) func(string) string { return func(k string) string { return kv[k] } }
	if res := (anthropicEnvCheck{getenv: env(nil)}).Run(context.Background()); res.Status != framework.OK {
		t.Fatalf("clean shell: %v %q", res.Status, res.Message)
	}
	if res := (anthropicEnvCheck{getenv: env(map[string]string{"CLAUDE_CODE_USE_BEDROCK": "0"})}).Run(context.Background()); res.Status != framework.OK {
		t.Fatalf("a switched-off provider is fine: %v %q", res.Status, res.Message)
	}
	res := anthropicEnvCheck{getenv: env(map[string]string{"ANTHROPIC_API_KEY": "sk-ant-x", "CLAUDE_CODE_USE_VERTEX": "1"})}.Run(context.Background())
	if res.Status != framework.Warn || !strings.Contains(res.Message, "ANTHROPIC_API_KEY and CLAUDE_CODE_USE_VERTEX are set") || strings.Contains(res.Message, "sk-ant-x") {
		t.Fatalf("got %v %q", res.Status, res.Message)
	}
}

type probeBackend struct{ err error }

func (b probeBackend) Set(string, string, string) error { return b.err }
func (b probeBackend) Get(string, string) (string, error) {
	if b.err != nil {
		return "", b.err
	}
	return "", keychain.ErrNotFound
}
func (b probeBackend) Delete(string, string) error { return b.err }

func TestKeychainCheck(t *testing.T) {
	run := func(mode string, backend keychain.Backend) (framework.Result, string) {
		t.Setenv(keychain.EnvStore, mode)
		dir := filepath.Join(t.TempDir(), "pathcreators")
		store := keychain.New(dir, "linux").WithBackend(backend)
		return keychainCheck{goos: "linux", store: func() (*keychain.Store, error) { return store, nil }}.Run(context.Background()), dir
	}
	noDBus := probeBackend{err: errors.New("no D-Bus")}
	if res, _ := run("", probeBackend{}); res.Status != framework.OK || !strings.Contains(res.Message, "Your system keyring works") {
		t.Errorf("working: %v %q", res.Status, res.Message)
	}
	if res, _ := run("", noDBus); res.Status != framework.OK || !strings.Contains(res.Message, "readable only by you") {
		t.Errorf("fallback: %v %q", res.Status, res.Message)
	}
	if res, _ := run("keychain", noDBus); res.Status != framework.Fail {
		t.Errorf("keychain required but broken: %v %q", res.Status, res.Message)
	}
	if res, _ := run("file", noDBus); res.Status != framework.OK {
		t.Errorf("file mode: %v %q", res.Status, res.Message)
	}
	// A credentials file others can read is a failure.
	t.Setenv(keychain.EnvStore, "file")
	dir := filepath.Join(t.TempDir(), "pathcreators")
	store := keychain.New(dir, "linux").WithBackend(noDBus)
	if _, err := store.Set("https://pc.example", "secret"); err != nil {
		t.Fatal(err)
	}
	if err := os.Chmod(store.FilePath(), 0o644); err != nil {
		t.Fatal(err)
	}
	res := keychainCheck{goos: "linux", store: func() (*keychain.Store, error) { return store, nil }}.Run(context.Background())
	if res.Status != framework.Fail || !strings.Contains(res.Fix, "chmod 600") {
		t.Errorf("loose permissions: %v %q", res.Status, res.Message)
	}
}
