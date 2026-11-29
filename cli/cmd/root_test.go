package cmd

import (
	"strings"
	"testing"

	"github.com/spf13/cobra"
)

func TestRootListsRegisteredSubcommands(t *testing.T) {
	root := newRootCmd()
	if len(root.Commands()) < len(factories) {
		t.Fatalf("root has %d subcommands, %d registered", len(root.Commands()), len(factories))
	}

	code, out, _ := execute(t, "--help")
	if code != 0 {
		t.Fatalf("exit code = %d, want 0", code)
	}
	for _, f := range factories {
		c := f()
		name := c.Name()
		if c.Hidden {
			if strings.Contains(out, "\n  "+name+" ") {
				t.Errorf("hidden command %q (Claude Code runs it) should not be listed", name)
			}
			continue
		}
		if !strings.Contains(out, name) {
			t.Errorf("help output does not list %q:\n%s", name, out)
		}
	}
	for _, name := range []string{"version", "setup", "doctor"} {
		if !strings.Contains(out, name) {
			t.Errorf("help output does not list %q", name)
		}
	}
	if strings.Contains(out, "completion") {
		t.Error("the completion command should be hidden from beginners")
	}
}

func TestRegisterAddsCommand(t *testing.T) {
	saved := factories
	t.Cleanup(func() { factories = saved })
	register(func() *cobra.Command {
		return &cobra.Command{Use: "hello", Short: "Say hello", Run: func(*cobra.Command, []string) {}}
	})

	code, out, _ := execute(t, "--help")
	if code != 0 || !strings.Contains(out, "hello") || !strings.Contains(out, "Say hello") {
		t.Fatalf("code=%d, help does not show the newly registered command:\n%s", code, out)
	}
}

func TestUnknownCommandIsFriendly(t *testing.T) {
	code, _, errOut := execute(t, "no-such-command")
	if code != 1 {
		t.Fatalf("exit code = %d, want 1", code)
	}
	if !strings.Contains(errOut, `creator --help`) {
		t.Fatalf("stderr should point to --help:\n%s", errOut)
	}
}

func TestVersionFlag(t *testing.T) {
	code, out, _ := execute(t, "--version")
	if code != 0 || !strings.HasPrefix(out, "creator ") {
		t.Fatalf("code=%d out=%q", code, out)
	}
}
