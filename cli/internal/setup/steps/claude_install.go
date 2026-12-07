package steps

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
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
	// Not cached: the registered step lives for the whole process, and the folders it
	// works on come from the environment (tests change it between runs).
	m, err := thisMachine()
	if err != nil {
		return nil, err
	}
	return &m, nil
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

// Remove is "creator uninstall --remove-claude-code" (framework.Remover). Without that flag
// it does nothing: Claude Code is the builder's, and stays. With it, Claude Code is removed
// only when it is unmistakably a native installation: ~/.local/bin/claude is a symlink into
// ~/.local/share/claude/versions/, the layout Anthropic's installer creates. Then both go,
// as Anthropic's uninstall steps say. Anything else (Homebrew, npm, a package manager, a
// launcher of the builder's own, native Windows) is left alone with an explanation, because
// Creator never guesses what it may delete. Claude Code's own settings (~/.claude) stay.
func (s *installClaude) Remove(_ context.Context, opts framework.RemoveOptions) ([]string, error) {
	if !options.RemoveClaudeCode {
		return nil, nil
	}
	m, err := s.machine()
	if err != nil {
		return nil, err
	}
	found := findClaude(m)
	if found == "" {
		return nil, nil
	}
	launcher := filepath.Join(m.home, ".local", "bin", "claude")
	share := filepath.Join(m.home, ".local", "share", "claude")
	if why := notNative(m, found, launcher, share); why != "" {
		return nil, fmt.Errorf("creator won't remove Claude Code at %s: %s. Remove it the way it was installed (for example: brew uninstall --cask claude-code, npm uninstall -g @anthropic-ai/claude-code, or Anthropic's steps at %s)", found, why, ClaudeDocsURL)
	}
	lines := []string{fmt.Sprintf("Claude Code (%s and %s; its settings in %s stay)", launcher, share, m.claudeDir)}
	if opts.DryRun {
		return lines, nil
	}
	if err := os.Remove(launcher); err != nil && !os.IsNotExist(err) {
		return nil, err
	}
	if err := os.RemoveAll(share); err != nil {
		return nil, err
	}
	return lines, saveRecord(m.creatorDir, installStepID, nil)
}

// notNative says why the claude found isn't a native installation ("" when it is).
func notNative(m *machine, found, launcher, share string) string {
	if m.goos == "windows" {
		return "on Windows Creator can't tell a native installation from another one"
	}
	if filepath.Clean(found) != filepath.Clean(launcher) {
		return fmt.Sprintf("the claude you run isn't the native launcher %s", launcher)
	}
	info, err := os.Lstat(launcher)
	if err != nil || info.Mode()&os.ModeSymlink == 0 {
		return fmt.Sprintf("%s isn't the link Anthropic's installer makes (it may be your own launcher)", launcher)
	}
	target, err := filepath.EvalSymlinks(launcher)
	if err != nil {
		return fmt.Sprintf("%s points to a file that doesn't exist", launcher)
	}
	versions, err := filepath.EvalSymlinks(filepath.Join(share, "versions"))
	if err != nil {
		return fmt.Sprintf("%s doesn't exist", filepath.Join(share, "versions"))
	}
	if rel, err := filepath.Rel(versions, target); err != nil || rel == "." || strings.HasPrefix(rel, "..") {
		return fmt.Sprintf("%s doesn't point into %s", launcher, filepath.Join(share, "versions"))
	}
	return ""
}
