package checks

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/launch"
	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
)

func init() {
	framework.Register(faithtechPluginCheck{inspect: steps.InspectPluginSettings, pinned: steps.PinnedPlugin})
}

// faithtechPluginCheck is the plain-"claude" parity check (CRT-06, CRT-08): the FaithTech
// plugin and its skill are on this computer at the version the event pins, and plain claude
// loads them (Claude Code's user settings enable faithtech@pathcreators from Creator's
// folder). That claude also uses the gateway is the claude-settings check's job.
type faithtechPluginCheck struct {
	inspect func() (steps.PluginSettingsReport, error)
	pinned  func(ctx context.Context) (*launch.PluginRef, error)
}

func (faithtechPluginCheck) ID() string    { return "faithtech-plugin" }
func (faithtechPluginCheck) Title() string { return "FaithTech plugin and skill" }
func (faithtechPluginCheck) Order() int    { return 38 }

func (c faithtechPluginCheck) Run(ctx context.Context) framework.Result {
	rep, err := c.inspect()
	if err != nil {
		return framework.Result{Status: framework.Fail, Message: fmt.Sprintf("Creator can't find its folders: %v", err), Fix: "Tell an organiser and attach: creator doctor --json"}
	}
	cctx, cancel := context.WithTimeout(ctx, networkTimeout)
	defer cancel()
	ref, pinErr := c.pinned(cctx)
	want := ""
	if ref != nil {
		want = ref.Version
	}
	switch {
	case pinErr == nil && want == "" && rep.PluginVersion == "":
		return framework.Result{Status: framework.Skip, Message: "This PathCreators server doesn't offer the FaithTech plugin yet."}
	case rep.PluginVersion == "":
		return framework.Result{Status: framework.Fail, Message: "The FaithTech plugin isn't on this computer.", Fix: `Run "creator setup" (or just "creator": it fetches it before starting).`}
	}
	var problems []string
	if ref != nil && launch.WantsPlugin(rep.PluginVersion, *ref) {
		problems = append(problems, fmt.Sprintf("it is v%s, but tonight's version is v%s", rep.PluginVersion, want))
	}
	for _, skill := range []string{"pathcreators-guide", "team-status", "help-me"} {
		if _, err := os.Stat(filepath.Join(rep.PluginDir, "skills", skill, "SKILL.md")); err != nil {
			problems = append(problems, fmt.Sprintf("its %s skill is missing", skill))
		}
	}
	switch {
	case rep.ReadErr != nil:
		problems = append(problems, fmt.Sprintf("Claude Code's settings can't be read (%v)", rep.ReadErr))
	case !rep.Marketplace || !rep.Enabled:
		problems = append(problems, "plain \"claude\" doesn't load it (only Creator sessions do)")
	}
	if len(problems) > 0 {
		return framework.Result{Status: framework.Warn, Message: "FaithTech plugin: " + strings.Join(problems, "; ") + ".", Fix: `Run "creator setup --repair" to fix it (it shows the change and asks first).`}
	}
	msg := fmt.Sprintf("FaithTech plugin and skill v%s, for Creator and plain claude.", rep.PluginVersion)
	if want != "" && want != rep.PluginVersion {
		msg = fmt.Sprintf("FaithTech plugin and skill v%s (newer than tonight's v%s), for Creator and plain claude.", rep.PluginVersion, want)
	} else if want != "" {
		msg = fmt.Sprintf("FaithTech plugin and skill v%s (tonight's version), for Creator and plain claude.", rep.PluginVersion)
	} else if pinErr != nil {
		msg += " (Couldn't check tonight's version with PathCreators.)"
	}
	return framework.Result{Status: framework.OK, Message: msg}
}
