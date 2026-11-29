package steps

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/faithtech/pathcreators/cli/internal/launch"
	"github.com/faithtech/pathcreators/cli/internal/setup/framework"
)

// fakePlugin writes a plugin folder the way launch.InstallPlugin leaves it.
func fakePlugin(t *testing.T, offered *launch.PluginRef) (*faithtechPlugin, *machine, *int) {
	t.Helper()
	m, _ := testMachine(t)
	installs := 0
	s := &faithtechPlugin{
		m:      m,
		pinned: func(context.Context, *machine) (*launch.PluginRef, error) { return offered, nil },
		install: func(_ context.Context, m *machine, ref launch.PluginRef) error {
			installs++
			dir := filepath.Join(launch.PluginDir(m.creatorDir), ".claude-plugin")
			if err := os.MkdirAll(dir, 0o700); err != nil {
				return err
			}
			return os.WriteFile(filepath.Join(dir, "plugin.json"), []byte(`{"name":"faithtech","version":"`+ref.Version+`"}`), 0o600)
		},
	}
	return s, m, &installs
}

func readJSON(t *testing.T, path string) map[string]any {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var v map[string]any
	if err := json.Unmarshal(data, &v); err != nil {
		t.Fatal(err)
	}
	return v
}

func TestPluginStepInstallsForCreatorAndPlainClaudeAndUndoes(t *testing.T) {
	captureNotes(t)
	ref := &launch.PluginRef{Version: "1.0.0", File: "faithtech-plugin_1.0.0.tar.gz"}
	s, m, installs := fakePlugin(t, ref)
	writeRaw(t, settingsFile(m), `{"model":"opus","enabledPlugins":{"other@x":true}}`)
	ctx := context.Background()

	if done, err := s.Check(ctx); err != nil || done {
		t.Fatalf("before: %v %v", done, err)
	}
	lines, _ := s.Preview(ctx)
	if !strings.Contains(strings.Join(lines, "\n"), "FaithTech plugin v1.0.0") {
		t.Fatal(lines)
	}
	if _, err := framework.Run(ctx, []framework.Step{s}, framework.Options{}); err != nil {
		t.Fatal(err)
	}
	got := readJSON(t, settingsFile(m))
	if got["model"] != "opus" {
		t.Fatal("the builder's own settings stay")
	}
	enabled := got["enabledPlugins"].(map[string]any)
	if enabled["faithtech@pathcreators"] != true || enabled["other@x"] != true {
		t.Fatal(enabled)
	}
	src := got["extraKnownMarketplaces"].(map[string]any)["pathcreators"].(map[string]any)["source"].(map[string]any)
	if src["source"] != "directory" || src["path"] != launch.MarketplaceDir(m.creatorDir) {
		t.Fatal(src)
	}
	// Idempotent: a re-run changes nothing and downloads nothing.
	sum, err := framework.Run(ctx, []framework.Step{s}, framework.Options{})
	if err != nil || len(sum.Changed) != 0 || *installs != 1 {
		t.Fatalf("%+v %v installs=%d", sum, err, *installs)
	}
	// The event's pin moves: setup brings the plugin along.
	ref.Version = "1.1.0"
	s.found = nil
	s.foundAt = s.foundAt.AddDate(-1, 0, 0)
	if done, _ := s.Check(ctx); done {
		t.Fatal("drift not noticed")
	}
	if _, err := framework.Run(ctx, []framework.Step{s}, framework.Options{}); err != nil || *installs != 2 {
		t.Fatal(err, *installs)
	}

	// An older version, not pinned by the event, never replaces a newer one.
	ref.Version = "1.0.5"
	s.found = nil
	s.foundAt = s.foundAt.AddDate(-1, 0, 0)
	if done, _ := s.Check(ctx); !done {
		t.Fatal("setup must not go back to an older plugin")
	}
	ref.EventPinned = true
	s.foundAt = s.foundAt.AddDate(-1, 0, 0)
	if done, _ := s.Check(ctx); done {
		t.Fatal("an event pin may go back")
	}
	ref.EventPinned, ref.Version = false, "1.1.0"
	s.foundAt = s.foundAt.AddDate(-1, 0, 0)

	if _, err := framework.UndoAll(ctx, []framework.Step{s}, framework.Options{}); err != nil {
		t.Fatal(err)
	}
	after := readJSON(t, settingsFile(m))
	if _, ok := after["extraKnownMarketplaces"]; ok {
		t.Fatal("the object setup created must go")
	}
	if e := after["enabledPlugins"].(map[string]any); len(e) != 1 || e["other@x"] != true {
		t.Fatal("the builder's other plugins stay", e)
	}
	if _, err := os.Stat(launch.MarketplaceDir(m.creatorDir)); !os.IsNotExist(err) {
		t.Fatal("the plugin folder must go")
	}
	if found, _ := s.HasRecord(ctx); found {
		t.Fatal("record left")
	}
}

func TestPluginStepWithNothingOfferedIsDone(t *testing.T) {
	s, m, installs := fakePlugin(t, nil)
	if done, err := s.Check(context.Background()); err != nil || !done {
		t.Fatal(done, err)
	}
	if lines, _ := s.Preview(context.Background()); len(lines) != 0 {
		t.Fatal(lines)
	}
	if _, err := os.Stat(settingsFile(m)); !os.IsNotExist(err) || *installs != 0 {
		t.Fatal("nothing to change")
	}
}

func TestPluginStepUndoCreatedFileAndRemoveWithoutRecord(t *testing.T) {
	captureNotes(t)
	s, m, _ := fakePlugin(t, &launch.PluginRef{Version: "1.0.0"})
	ctx := context.Background()
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	if err := s.Undo(ctx); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(settingsFile(m)); !os.IsNotExist(err) {
		t.Fatal("setup created settings.json: undo removes it")
	}
	// Record lost: uninstall recognises Creator's keys and removes only those.
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(filepath.Join(m.creatorDir, stateFile)); err != nil {
		t.Fatal(err)
	}
	lines, err := s.Remove(ctx, framework.RemoveOptions{DryRun: true})
	if err != nil || len(lines) != 2 {
		t.Fatal(lines, err)
	}
	if _, err := s.Remove(ctx, framework.RemoveOptions{}); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(settingsFile(m)); !os.IsNotExist(err) {
		t.Fatal("only Creator's keys were there")
	}
	// Someone else's marketplace named pathcreators is not ours.
	writeRaw(t, settingsFile(m), `{"extraKnownMarketplaces":{"pathcreators":{"source":{"source":"github","repo":"x/y"}}},"enabledPlugins":{"faithtech@pathcreators":true}}`)
	if lines, _ := s.Remove(ctx, framework.RemoveOptions{}); len(lines) != 0 {
		t.Fatal(lines)
	}
}
