package checks

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/launch"
	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
)

// skillPlugin is a plugin folder whose skills/faithtech/SKILL.md holds frontmatter (none if
// frontmatter is "").
func skillPlugin(t *testing.T, frontmatter string) string {
	t.Helper()
	dir := t.TempDir()
	if frontmatter == "" {
		return dir
	}
	skill := filepath.Join(dir, "skills", skillName)
	if err := os.MkdirAll(skill, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(skill, "SKILL.md"), []byte(frontmatter+"\n# FaithTech build guide\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	return dir
}

func frontmatter(version string) string {
	return "---\nname: faithtech\ndescription: FaithTech build guide. Use when the builder asks where to start.\nmetadata:\n  version: \"" + version + "\"\n---"
}

func TestFaithTechSkillCheck(t *testing.T) {
	allowed := true
	run := func(dir, pluginVersion, pinned string, pinErr error) framework.Result {
		c := faithtechSkillCheck{
			inspect: func() (steps.PluginSettingsReport, error) {
				return steps.PluginSettingsReport{PluginDir: dir, PluginVersion: pluginVersion, Marketplace: true, Enabled: true, SkillsRule: "Read(//x/skills/**)", SkillsAllowed: allowed}, nil
			},
			pinned: func(context.Context) (*launch.PluginRef, error) {
				if pinned == "" {
					return nil, pinErr
				}
				return &launch.PluginRef{Version: pinned}, pinErr
			},
		}
		return c.Run(context.Background())
	}
	good := skillPlugin(t, frontmatter("1.2.0"))

	cases := []struct {
		name          string
		dir, plugin   string
		pinned        string
		pinErr        error
		status        framework.Status
		message, hint string
	}{
		{"tonight's version", good, "1.2.0", "1.2.0", nil, framework.OK, "v1.2.0 (tonight's version).", ""},
		{"behind the pin", good, "1.2.0", "1.3.0", nil, framework.Warn, "tonight's version is v1.3.0", "creator setup --repair"},
		{"newer than the pin is kept", good, "1.2.0", "1.1.0", nil, framework.OK, "newer than tonight's v1.1.0", ""},
		{"offline", good, "1.2.0", "", errors.New("offline"), framework.OK, "Couldn't check tonight's version", ""},
		{"no pin, server answered", good, "1.2.0", "", nil, framework.OK, "v1.2.0.", ""},
		{"plugin without the skill", skillPlugin(t, ""), "1.2.0", "1.2.0", nil, framework.Warn, "has no FaithTech skill", "creator setup --repair"},
		{"skill from another build", skillPlugin(t, frontmatter("1.1.0")), "1.2.0", "1.2.0", nil, framework.Warn, "skill is v1.1.0, but the plugin around it is v1.2.0", "creator setup --repair"},
		{"unstamped source copy", skillPlugin(t, frontmatter("source")), "1.2.0", "1.2.0", nil, framework.Warn, "has no version, so it didn't come with the FaithTech plugin v1.2.0", "creator setup --repair"},
		{"no version at all", skillPlugin(t, "---\nname: faithtech\ndescription: x\n---"), "1.2.0", "", nil, framework.Warn, "has no version", "creator setup --repair"},
		{"damaged", skillPlugin(t, "---\nname: other\nmetadata:\n  version: 1.2.0\n---"), "1.2.0", "", nil, framework.Warn, "damaged", "creator setup --repair"},
		{"no frontmatter", skillPlugin(t, "# just a heading"), "1.2.0", "", nil, framework.Warn, "can't be read", "creator setup --repair"},
		{"no plugin, pinned", t.TempDir(), "", "1.2.0", nil, framework.Fail, "isn't on this computer", "creator setup"},
		{"no plugin, offline", t.TempDir(), "", "", errors.New("offline"), framework.Fail, "isn't on this computer", "creator setup"},
		{"not offered", t.TempDir(), "", "", nil, framework.Skip, "doesn't offer", ""},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			r := run(tc.dir, tc.plugin, tc.pinned, tc.pinErr)
			if r.Status != tc.status || !strings.Contains(r.Message, tc.message) || !strings.Contains(r.Fix, tc.hint) {
				t.Fatalf("got %+v, want status %v with %q (fix %q)", r, tc.status, tc.message, tc.hint)
			}
			if r.Status >= framework.Warn && r.Fix == "" {
				t.Fatalf("a warning needs a fix: %+v", r)
			}
		})
	}
	allowed = false
	if r := run(good, "1.2.0", "1.2.0", nil); r.Status != framework.Warn || !strings.Contains(r.Message, "has to ask before reading its guides") || !strings.Contains(r.Message, "Read(//x/skills/**)") || r.Fix == "" {
		t.Fatalf("without the read rule: %+v", r)
	}
}

func TestFaithTechSkillCheckFolderError(t *testing.T) {
	c := faithtechSkillCheck{
		inspect: func() (steps.PluginSettingsReport, error) { return steps.PluginSettingsReport{}, errors.New("no home") },
		pinned:  func(context.Context) (*launch.PluginRef, error) { return nil, nil },
	}
	if r := c.Run(context.Background()); r.Status != framework.Fail || r.Fix == "" {
		t.Fatalf("%+v", r)
	}
}

// The skill in this repository is what package.sh bundles: its frontmatter must parse, name
// the skill and describe it, and carry the placeholder package.sh replaces with the plugin
// version.
func TestRepositorySkillFrontmatter(t *testing.T) {
	s, err := readSkill(filepath.Join("..", "..", "..", "..", "skill", "faithtech", "SKILL.md"))
	if err != nil {
		t.Fatal(err)
	}
	if s.Name != skillName || s.Version != unpackaged {
		t.Fatalf("%+v", s)
	}
	if n := len(s.Description); n < 100 || n > 1024 {
		t.Fatalf("description is %d characters; Claude Code needs 1 to 1024, and it should say when to use the skill", n)
	}
	if !strings.Contains(s.Description, "where to start") {
		t.Fatalf("the description should match \"I have an idea, where do I start?\": %q", s.Description)
	}
}
