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

func pluginDir(t *testing.T, version string, skills ...string) string {
	t.Helper()
	dir := t.TempDir()
	for _, s := range skills {
		if err := os.MkdirAll(filepath.Join(dir, "skills", s), 0o700); err != nil {
			t.Fatal(err)
		}
		_ = os.WriteFile(filepath.Join(dir, "skills", s, "SKILL.md"), []byte("x"), 0o600)
	}
	return dir
}

func TestFaithTechPluginParityCheck(t *testing.T) {
	all := []string{"pathcreators-guide", "team-status", "help-me"}
	healthy := steps.PluginSettingsReport{File: "settings.json", Marketplace: true, Enabled: true, PluginDir: pluginDir(t, "1.0.0", all...), PluginVersion: "1.0.0"}
	run := func(rep steps.PluginSettingsReport, pinned string, pinErr error) framework.Result {
		c := faithtechPluginCheck{
			inspect: func() (steps.PluginSettingsReport, error) { return rep, nil },
			pinned: func(context.Context) (*launch.PluginRef, error) {
				if pinned == "" {
					return nil, pinErr
				}
				return &launch.PluginRef{Version: pinned}, pinErr
			},
		}
		return c.Run(context.Background())
	}
	if r := run(healthy, "1.0.0", nil); r.Status != framework.OK || !strings.Contains(r.Message, "tonight's version") {
		t.Fatalf("%+v", r)
	}
	if r := run(healthy, "1.1.0", nil); r.Status != framework.Warn || !strings.Contains(r.Message, "tonight's version is v1.1.0") || r.Fix == "" {
		t.Fatalf("drift: %+v", r)
	}
	if r := run(healthy, "0.9.0", nil); r.Status != framework.OK || !strings.Contains(r.Message, "newer than tonight's v0.9.0") {
		t.Fatalf("a newer plugin is kept: %+v", r)
	}
	plainOff := healthy
	plainOff.Enabled = false
	if r := run(plainOff, "1.0.0", nil); r.Status != framework.Warn || !strings.Contains(r.Message, `plain "claude" doesn't load it`) {
		t.Fatalf("parity: %+v", r)
	}
	noSkill := healthy
	noSkill.PluginDir = pluginDir(t, "1.0.0", "team-status", "help-me")
	if r := run(noSkill, "", errors.New("offline")); r.Status != framework.Warn || !strings.Contains(r.Message, "pathcreators-guide skill is missing") {
		t.Fatalf("skill: %+v", r)
	}
	if r := run(steps.PluginSettingsReport{}, "1.0.0", nil); r.Status != framework.Fail {
		t.Fatalf("missing: %+v", r)
	}
	if r := run(steps.PluginSettingsReport{}, "", nil); r.Status != framework.Skip {
		t.Fatalf("not offered: %+v", r)
	}
}
