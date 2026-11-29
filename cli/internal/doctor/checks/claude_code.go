package checks

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"

	"github.com/faithtech/pathcreators/cli/internal/doctor/framework"
)

func init() {
	framework.Register(claudeCodeCheck{
		lookPath: exec.LookPath,
		run: func(ctx context.Context, name string, args ...string) ([]byte, error) {
			ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
			defer cancel()
			return exec.CommandContext(ctx, name, args...).CombinedOutput()
		},
		getenv: os.Getenv,
		home:   os.UserHomeDir,
		goos:   runtime.GOOS,
	})
}

// claudeCodeCheck reports whether Claude Code is installed and starts, and whether a
// variable in the shell would make it skip PathCreators (ANTHROPIC_AUTH_TOKEN and
// ANTHROPIC_API_KEY take priority over the apiKeyHelper "creator setup" writes).
type claudeCodeCheck struct {
	lookPath func(string) (string, error)
	run      func(ctx context.Context, name string, args ...string) ([]byte, error)
	getenv   func(string) string
	home     func() (string, error)
	goos     string
}

func (claudeCodeCheck) ID() string    { return "claude-code" }
func (claudeCodeCheck) Title() string { return "Claude Code" }
func (claudeCodeCheck) Order() int    { return 30 }

func (c claudeCodeCheck) find() string {
	if path, err := c.lookPath("claude"); err == nil {
		return path
	}
	home, err := c.home()
	if err != nil {
		return ""
	}
	name := "claude"
	if c.goos == "windows" {
		name = "claude.exe"
	}
	path := filepath.Join(home, ".local", "bin", name)
	if info, err := os.Stat(path); err == nil && !info.IsDir() {
		return path
	}
	return ""
}

func (c claudeCodeCheck) Run(ctx context.Context) framework.Result {
	path := c.find()
	if path == "" {
		return framework.Result{
			Status:  framework.Warn,
			Message: "Claude Code isn't installed.",
			Fix:     "Install it from https://code.claude.com/docs/en/setup, or run: creator setup --install-claude-code",
		}
	}
	out, err := c.run(ctx, path, "--version")
	version := strings.TrimSpace(string(out))
	if err != nil || !strings.Contains(version, "Claude Code") {
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("Claude Code is installed (%s) but didn't start.", path),
			Fix:     "Reinstall it with Anthropic's steps at https://code.claude.com/docs/en/setup, then run creator doctor again.",
		}
	}
	for _, name := range []string{"ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"} {
		if c.getenv(name) != "" {
			return framework.Result{
				Status:  framework.Warn,
				Message: fmt.Sprintf("Claude Code %s works, but %s is set in your shell, so it won't use PathCreators.", version, name),
				Fix:     fmt.Sprintf("Remove %s from your shell profile (for example ~/.zshrc or ~/.bashrc), then open a new terminal.", name),
			}
		}
	}
	return framework.Result{Status: framework.OK, Message: fmt.Sprintf("Claude Code %s.", version)}
}
