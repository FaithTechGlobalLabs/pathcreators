package steps

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/faithtech/pathcreators/cli/internal/setup/framework"
)

// installClaude makes sure the official Claude Code is installed (INS-03). Creator runs
// Claude Code; it never modifies, wraps or patches it (ADR-009).
//
// When "claude" can't be found, the step stops and shows Anthropic's install instructions
// for this computer. It runs Anthropic's official installer itself only when the builder
// asks with --install-claude-code, and says exactly what it runs first. If claude is there
// but doesn't start, setup leaves it alone: "creator doctor" reports it.
//
// Undo keeps Claude Code installed: the builder may use it without PathCreators, and
// removing it is their choice (E06.S5's uninstall offers it).
type installClaude struct {
	m *machine
}

const installStepID = "claude-code"

func init() { framework.Register(&installClaude{}) }

// ClaudeDocsURL is Anthropic's page on installing Claude Code.
const ClaudeDocsURL = "https://code.claude.com/docs/en/setup"

// claudeInstaller is Anthropic's documented native installer for an OS: what a person types,
// and how setup runs it with --install-claude-code (no execution-policy changes on Windows).
func claudeInstaller(goos string) (typed string, argv []string) {
	if goos == "windows" {
		cmd := "irm https://claude.ai/install.ps1 | iex"
		return cmd, []string{"powershell", "-NoProfile", "-Command", cmd}
	}
	cmd := "curl -fsSL https://claude.ai/install.sh | bash"
	return cmd, []string{"bash", "-c", cmd}
}

type installRecord struct {
	// InstalledByCreator is true when setup ran Claude Code's installer.
	InstalledByCreator bool `json:"installed_by_creator"`
}

func (s *installClaude) ID() string { return installStepID }
func (s *installClaude) Order() int { return 10 }
func (s *installClaude) Title() string {
	return "Make sure Claude Code is installed (Creator runs Claude Code, unchanged; undo keeps it)"
}

func (s *installClaude) machine() (*machine, error) {
	if s.m != nil {
		return s.m, nil
	}
	m, err := thisMachine()
	if err != nil {
		return nil, err
	}
	s.m = &m
	return s.m, nil
}

// findClaude returns the claude program: on PATH, or where the native installer puts it.
func findClaude(m *machine) string {
	if path, err := m.lookPath("claude"); err == nil {
		return path
	}
	name := "claude"
	if m.goos == "windows" {
		name = "claude.exe"
	}
	path := filepath.Join(m.home, ".local", "bin", name)
	if info, err := os.Stat(path); err == nil && !info.IsDir() {
		return path
	}
	return ""
}

// Check reports done once claude is installed, even if it doesn't start: reinstalling is
// not the fix for that ("creator doctor" explains).
func (s *installClaude) Check(context.Context) (bool, error) {
	m, err := s.machine()
	if err != nil {
		return false, err
	}
	return findClaude(m) != "", nil
}

func (s *installClaude) Preview(context.Context) ([]string, error) {
	m, err := s.machine()
	if err != nil {
		return nil, err
	}
	typed, _ := claudeInstaller(m.goos)
	if options.InstallClaudeCode {
		return []string{fmt.Sprintf("will run Anthropic's official installer: %s", typed)}, nil
	}
	return []string{
		"Claude Code isn't installed yet. Setup won't download and run an installer unless you ask:",
		fmt.Sprintf("install it yourself (%s), or run: creator setup --install-claude-code", ClaudeDocsURL),
	}, nil
}

func (s *installClaude) Apply(ctx context.Context) error {
	m, err := s.machine()
	if err != nil {
		return err
	}
	typed, argv := claudeInstaller(m.goos)
	if !options.InstallClaudeCode {
		return fmt.Errorf("this computer doesn't have Claude Code yet. Install it with Anthropic's instructions at %s; on this computer that is:\n      %s\n    Then run creator setup again. Or let setup run that official installer for you: creator setup --install-claude-code",
			ClaudeDocsURL, typed)
	}
	note("Running Anthropic's official Claude Code installer: %s", typed)
	if out, err := m.run(ctx, argv[0], argv[1:]...); err != nil {
		return fmt.Errorf("the Claude Code installer didn't finish (%v). Its output:\n%s\nYou can install it yourself from %s, then run creator setup again",
			err, tail(out, 2000), ClaudeDocsURL)
	}
	if findClaude(m) == "" {
		return fmt.Errorf("the installer finished, but claude still isn't on your PATH; open a new terminal, then run creator setup again")
	}
	return saveRecord(m.creatorDir, installStepID, installRecord{InstalledByCreator: true})
}

// HasRecord: there is something to undo only if setup installed Claude Code.
func (s *installClaude) HasRecord(context.Context) (bool, error) {
	m, err := s.machine()
	if err != nil {
		return false, err
	}
	var rec installRecord
	return loadRecord(m.creatorDir, installStepID, &rec)
}

// Undo leaves Claude Code installed and forgets that setup installed it.
func (s *installClaude) Undo(context.Context) error {
	m, err := s.machine()
	if err != nil {
		return err
	}
	note("Claude Code stays installed (setup installed it; remove it with Anthropic's uninstall steps if you want).")
	return saveRecord(m.creatorDir, installStepID, nil)
}

func tail(out []byte, n int) string {
	text := strings.TrimSpace(string(out))
	if len(text) > n {
		text = "…" + text[len(text)-n:]
	}
	if text == "" {
		return "(no output)"
	}
	return text
}
