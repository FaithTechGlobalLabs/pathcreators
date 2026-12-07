package checks

import (
	"bufio"
	"bytes"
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
	framework.Register(faithtechSkillCheck{inspect: steps.InspectPluginSettings, pinned: steps.PinnedPlugin})
}

// skillName is the FaithTech build guide skill (E09.S1; SKL-01, SKL-04, INS-04). It ships
// inside the FaithTech plugin as skills/<skillName>/, and creator-plugin/package.sh writes
// the plugin's version into its SKILL.md frontmatter (metadata.version).
const skillName = "faithtech"

// unpackaged is the version a SKILL.md holds before package.sh writes the plugin version in.
const unpackaged = "source"

// faithtechSkillCheck confirms the FaithTech skill is on this computer, intact, at the
// version the builder's event pins. It only reads: Creator's copy of the plugin, and (bounded)
// the pinned version from PathCreators. It also checks Claude Code's settings let Claude read
// the skill's topic files without asking (the rule setup adds). That plain "claude" loads the
// plugin, and so the skill, is the faithtech-plugin check's job.
type faithtechSkillCheck struct {
	inspect func() (steps.PluginSettingsReport, error)
	pinned  func(ctx context.Context) (*launch.PluginRef, error)
}

func (faithtechSkillCheck) ID() string    { return "faithtech-skill" }
func (faithtechSkillCheck) Title() string { return "FaithTech skill" }
func (faithtechSkillCheck) Order() int    { return 39 }

func (c faithtechSkillCheck) Run(ctx context.Context) framework.Result {
	const repair = `Run "creator setup --repair": it reinstalls tonight's FaithTech plugin and skill (it shows the change and asks first).`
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
	if rep.PluginVersion == "" {
		if pinErr == nil && want == "" {
			return framework.Result{Status: framework.Skip, Message: "This PathCreators server doesn't offer the FaithTech plugin and skill yet."}
		}
		return framework.Result{Status: framework.Fail, Message: "The FaithTech skill isn't on this computer.", Fix: `Run "creator setup" (or just "creator": it fetches it before starting).`}
	}
	skill, err := readSkill(filepath.Join(rep.PluginDir, "skills", skillName, "SKILL.md"))
	switch {
	case os.IsNotExist(err):
		return framework.Result{Status: framework.Warn, Message: fmt.Sprintf("The FaithTech plugin v%s on this computer has no FaithTech skill.", rep.PluginVersion), Fix: repair}
	case err != nil:
		return framework.Result{Status: framework.Warn, Message: fmt.Sprintf("The FaithTech skill can't be read: %v.", err), Fix: repair}
	case skill.Name != skillName || skill.Description == "":
		return framework.Result{Status: framework.Warn, Message: "The FaithTech skill is damaged: its name or description is missing.", Fix: repair}
	case skill.Version != rep.PluginVersion:
		if skill.Version == "" || skill.Version == unpackaged {
			return framework.Result{Status: framework.Warn, Message: fmt.Sprintf("The FaithTech skill has no version, so it didn't come with the FaithTech plugin v%s.", rep.PluginVersion), Fix: repair}
		}
		return framework.Result{Status: framework.Warn, Message: fmt.Sprintf("The FaithTech skill is v%s, but the plugin around it is v%s.", skill.Version, rep.PluginVersion), Fix: repair}
	}
	if ref != nil && launch.WantsPlugin(skill.Version, *ref) {
		return framework.Result{Status: framework.Warn, Message: fmt.Sprintf("The FaithTech skill is v%s, but tonight's version is v%s.", skill.Version, want), Fix: repair}
	}
	if rep.ReadErr == nil && !rep.SkillsAllowed {
		return framework.Result{Status: framework.Warn, Message: fmt.Sprintf("The FaithTech skill v%s is here, but Claude has to ask before reading its guides (Claude Code's settings don't allow %s).", skill.Version, rep.SkillsRule), Fix: repair}
	}
	switch {
	case want == skill.Version:
		return framework.Result{Status: framework.OK, Message: fmt.Sprintf("v%s (tonight's version).", skill.Version)}
	case want != "":
		return framework.Result{Status: framework.OK, Message: fmt.Sprintf("v%s (newer than tonight's v%s).", skill.Version, want)}
	case pinErr != nil:
		return framework.Result{Status: framework.OK, Message: fmt.Sprintf("v%s. (Couldn't check tonight's version with PathCreators.)", skill.Version)}
	}
	return framework.Result{Status: framework.OK, Message: fmt.Sprintf("v%s.", skill.Version)}
}

// skillInfo is what the check reads from a SKILL.md frontmatter.
type skillInfo struct {
	Name        string
	Description string
	Version     string // metadata.version
}

// readSkill reads the frontmatter of the SKILL.md at path: the block between the first two
// "---" lines. Only the keys the check needs are read, so no YAML library is needed.
func readSkill(path string) (skillInfo, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return skillInfo{}, err
	}
	var s skillInfo
	sc := bufio.NewScanner(bytes.NewReader(data))
	if !sc.Scan() || strings.TrimSpace(sc.Text()) != "---" {
		return s, fmt.Errorf("%s has no frontmatter", filepath.Base(path))
	}
	inMetadata := false
	for sc.Scan() {
		line := strings.TrimRight(sc.Text(), " \t\r")
		if line == "---" {
			return s, nil
		}
		indented := strings.HasPrefix(line, " ") || strings.HasPrefix(line, "\t")
		key, value, ok := strings.Cut(strings.TrimSpace(line), ":")
		if !ok {
			continue
		}
		value = unquote(strings.TrimSpace(value))
		switch {
		case !indented:
			inMetadata = key == "metadata"
			switch key {
			case "name":
				s.Name = value
			case "description":
				s.Description = value
			}
		case inMetadata && key == "version":
			s.Version = value
		}
	}
	return s, fmt.Errorf("%s's frontmatter isn't closed", filepath.Base(path))
}

func unquote(v string) string {
	if len(v) >= 2 && (v[0] == '"' && v[len(v)-1] == '"' || v[0] == '\'' && v[len(v)-1] == '\'') {
		return v[1 : len(v)-1]
	}
	return v
}
