package steps

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/launch"
	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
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
			if err := os.WriteFile(filepath.Join(dir, "plugin.json"), []byte(`{"name":"faithtech","version":"`+ref.Version+`"}`), 0o600); err != nil {
				return err
			}
			skill := filepath.Join(launch.PluginDir(m.creatorDir), "skills", "faithtech")
			if err := os.MkdirAll(skill, 0o700); err != nil {
				return err
			}
			if err := os.WriteFile(filepath.Join(skill, "SKILL.md"), []byte("guide "+ref.Version), 0o600); err != nil {
				return err
			}
			return launch.RecordInstall(m.creatorDir, ref.Version, ref.SHA256)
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
	if err != nil || len(lines) != 3 {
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

func allowRules(t *testing.T, m *machine) []string {
	t.Helper()
	perms, ok := readJSON(t, settingsFile(m))["permissions"].(map[string]any)
	if !ok {
		return nil
	}
	var out []string
	for _, r := range perms["allow"].([]any) {
		out = append(out, r.(string))
	}
	return out
}

func TestSkillsReadRuleIsExactlyThePluginsSkillsFolder(t *testing.T) {
	if got := SkillsReadRule("/home/maya/.config/pathcreators", "linux"); got != "Read(//home/maya/.config/pathcreators/plugins/faithtech/skills/**)" {
		t.Fatal(got)
	}
	if got := SkillsReadRule(`C:\Users\Maya\AppData\Roaming\pathcreators`, "windows"); got != "Read(//c/Users/Maya/AppData/Roaming/pathcreators/plugins/faithtech/skills/**)" {
		t.Fatal(got)
	}
}

func TestPluginStepAllowsReadingTheSkillAndUndoKeepsTheBuildersRules(t *testing.T) {
	captureNotes(t)
	s, m, _ := fakePlugin(t, &launch.PluginRef{Version: "1.0.0"})
	ctx := context.Background()
	rule := skillsRules(m)[0]
	writeRaw(t, settingsFile(m), `{"permissions":{"allow":["Bash(npm test)"],"deny":["Read(./.env)"]}}`)
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	if got := allowRules(t, m); len(got) != 2 || got[0] != "Bash(npm test)" || got[1] != rule {
		t.Fatal(got)
	}
	if done, err := s.Check(ctx); err != nil || !done {
		t.Fatal(done, err)
	}
	// Applying again doesn't add it twice.
	if err := s.Apply(ctx); err != nil || len(allowRules(t, m)) != 2 {
		t.Fatal(err, allowRules(t, m))
	}
	// The builder removes the rule: setup notices and puts it back.
	setAllow(t, m, "Bash(npm test)")
	if done, _ := s.Check(ctx); done {
		t.Fatal("a missing rule must be noticed")
	}
	if err := s.Apply(ctx); err != nil || len(allowRules(t, m)) != 2 {
		t.Fatal(err)
	}
	// The builder adds a rule of their own after setup; undo takes only setup's.
	setAllow(t, m, append(allowRules(t, m), "Read(./docs/**)")...)
	if err := s.Undo(ctx); err != nil {
		t.Fatal(err)
	}
	after := readJSON(t, settingsFile(m))
	got := after["permissions"].(map[string]any)
	if a := got["allow"].([]any); len(a) != 2 || a[0] != "Bash(npm test)" || a[1] != "Read(./docs/**)" {
		t.Fatal(a)
	}
	if d := got["deny"].([]any); len(d) != 1 {
		t.Fatal("the builder's deny rules stay", d)
	}
}

func TestPluginStepUndoRemovesTheListAndObjectItCreated(t *testing.T) {
	captureNotes(t)
	s, m, _ := fakePlugin(t, &launch.PluginRef{Version: "1.0.0"})
	ctx := context.Background()
	writeRaw(t, settingsFile(m), `{"model":"opus"}`)
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	if got := allowRules(t, m); len(got) != 1 {
		t.Fatal(got)
	}
	if err := s.Undo(ctx); err != nil {
		t.Fatal(err)
	}
	after := readJSON(t, settingsFile(m))
	if _, ok := after["permissions"]; ok || after["model"] != "opus" || len(after) != 1 {
		t.Fatal("only the builder's settings stay", after)
	}
}

func TestPluginStepLeavesARuleTheBuilderAlreadyHad(t *testing.T) {
	captureNotes(t)
	s, m, _ := fakePlugin(t, &launch.PluginRef{Version: "1.0.0"})
	ctx := context.Background()
	rule := skillsRules(m)[0]
	data, _ := json.Marshal(map[string]any{"permissions": map[string]any{"allow": []string{rule}}})
	writeRaw(t, settingsFile(m), string(data))
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	if got := allowRules(t, m); len(got) != 1 {
		t.Fatal("not added twice", got)
	}
	if err := s.Undo(ctx); err != nil {
		t.Fatal(err)
	}
	if got := allowRules(t, m); len(got) != 1 || got[0] != rule {
		t.Fatal("it was the builder's: it stays", got)
	}
}

func TestPluginStepAddsTheRuleToARecordFromBefore(t *testing.T) {
	captureNotes(t)
	s, m, _ := fakePlugin(t, &launch.PluginRef{Version: "1.0.0"})
	ctx := context.Background()
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	// What an E06.S6 install left: no rule in settings, none in the record.
	var rec pluginRecord
	if _, err := loadRecord(m.creatorDir, pluginStepID, &rec); err != nil {
		t.Fatal(err)
	}
	rec.AllowRules, rec.CreatedAllow = nil, false
	delete(rec.CreatedParent, "permissions")
	if err := saveRecord(m.creatorDir, pluginStepID, rec); err != nil {
		t.Fatal(err)
	}
	settings := readJSON(t, settingsFile(m))
	delete(settings, "permissions")
	data, _ := json.Marshal(settings)
	writeRaw(t, settingsFile(m), string(data))

	if done, _ := s.Check(ctx); done {
		t.Fatal("the missing rule must be noticed")
	}
	if err := s.Apply(ctx); err != nil || len(allowRules(t, m)) != 1 {
		t.Fatal(err)
	}
	if err := s.Undo(ctx); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(settingsFile(m)); !os.IsNotExist(err) {
		t.Fatal("setup created settings.json, and everything in it was setup's")
	}
}

// setAllow replaces permissions.allow, as a builder editing settings.json would.
func setAllow(t *testing.T, m *machine, rules ...string) {
	t.Helper()
	settings := readJSON(t, settingsFile(m))
	settings["permissions"].(map[string]any)["allow"] = rules
	data, err := json.Marshal(settings)
	if err != nil {
		t.Fatal(err)
	}
	writeRaw(t, settingsFile(m), string(data))
}

// E06.S6's Creator installed plugin 1.0.0 without the FaithTech skill and without a record of
// what it installed. Setup reinstalls when the event's bundle differs, even at the same
// version, and repairs a plugin whose skill went missing.
func TestPluginStepReinstallsADifferentOrDamagedBundle(t *testing.T) {
	captureNotes(t)
	ref := &launch.PluginRef{Version: "1.0.0", File: "faithtech-plugin_1.0.0.tar.gz", SHA256: strings.Repeat("a", 64)}
	s, m, installs := fakePlugin(t, ref)
	ctx := context.Background()
	old := filepath.Join(launch.PluginDir(m.creatorDir), ".claude-plugin")
	if err := os.MkdirAll(old, 0o700); err != nil {
		t.Fatal(err)
	}
	writeRaw(t, filepath.Join(old, "plugin.json"), `{"name":"faithtech","version":"1.0.0"}`)
	for _, skill := range []string{"pathcreators-guide", "team-status", "help-me"} {
		dir := filepath.Join(launch.PluginDir(m.creatorDir), "skills", skill)
		_ = os.MkdirAll(dir, 0o700)
		writeRaw(t, filepath.Join(dir, "SKILL.md"), "x")
	}
	if done, err := s.Check(ctx); err != nil || done {
		t.Fatal("same version, but not the event's bundle: setup must notice", done, err)
	}
	lines, _ := s.Preview(ctx)
	if !strings.Contains(lines[0], "reinstall the FaithTech plugin v1.0.0, because it can't be checked") {
		t.Fatal(lines)
	}
	if _, err := framework.Run(ctx, []framework.Step{s}, framework.Options{}); err != nil || *installs != 1 {
		t.Fatal(err, *installs)
	}
	skill := filepath.Join(launch.PluginDir(m.creatorDir), "skills", "faithtech", "SKILL.md")
	if _, err := os.Stat(skill); err != nil {
		t.Fatal("the new bundle brings the skill", err)
	}
	if done, _ := s.Check(ctx); !done {
		t.Fatal("repaired")
	}

	// The skill goes missing: the next setup (or setup --repair) puts it back.
	_ = os.Remove(skill)
	if done, _ := s.Check(ctx); done {
		t.Fatal("a missing skill must be noticed")
	}
	if err := s.Apply(ctx); err != nil || *installs != 2 {
		t.Fatal(err, *installs)
	}
	// The event's bundle is rebuilt at the same version (a new checksum): reinstalled too.
	ref.SHA256 = strings.Repeat("b", 64)
	s.found = nil
	s.foundAt = s.foundAt.AddDate(-1, 0, 0)
	if done, _ := s.Check(ctx); done {
		t.Fatal("a different bundle must be noticed")
	}
	if err := s.Apply(ctx); err != nil || *installs != 3 {
		t.Fatal(err, *installs)
	}
	if done, _ := s.Check(ctx); !done {
		t.Fatal("up to date")
	}
}

func TestSkillsRulesNameThePathClaudeSeesAndTheRealOne(t *testing.T) {
	captureNotes(t)
	real := t.TempDir()
	link := filepath.Join(t.TempDir(), "link")
	if err := os.Symlink(real, link); err != nil {
		t.Skip("no symlinks here:", err)
	}
	resolved, _ := filepath.EvalSymlinks(real)
	m := &machine{creatorDir: link, goos: "linux"}
	want := []string{SkillsReadRule(link, "linux"), SkillsReadRule(resolved, "linux")}
	if got := skillsRules(m); !slices.Equal(got, want) {
		t.Fatalf("%v, want %v", got, want)
	}
	if got := skillsRules(&machine{creatorDir: resolved, goos: "linux"}); len(got) != 1 {
		t.Fatalf("no symlink, one rule: %v", got)
	}

	// Setup adds both, undo removes both.
	s, fm, _ := fakePlugin(t, &launch.PluginRef{Version: "1.0.0"})
	target := t.TempDir()
	linked := filepath.Join(t.TempDir(), "creator-link")
	if err := os.Symlink(target, linked); err != nil {
		t.Fatal(err)
	}
	fm.creatorDir = linked
	writeRaw(t, settingsFile(fm), `{"permissions":{"allow":["Bash(ls)"]}}`)
	if err := s.Apply(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got := allowRules(t, fm); len(got) != 3 || !slices.Contains(got, skillsRules(fm)[1]) {
		t.Fatal(got)
	}
	if err := s.Undo(context.Background()); err != nil {
		t.Fatal(err)
	}
	if got := allowRules(t, fm); len(got) != 1 || got[0] != "Bash(ls)" {
		t.Fatal(got)
	}
}
