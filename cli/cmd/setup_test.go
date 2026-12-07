package cmd

import (
	"bytes"
	"context"
	"errors"
	"os"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
)

type memStep struct {
	id       string
	done     bool
	applyErr error
}

func (s *memStep) ID() string                          { return s.id }
func (s *memStep) Title() string                       { return "Step " + s.id }
func (s *memStep) Order() int                          { return 0 }
func (s *memStep) Check(context.Context) (bool, error) { return s.done, nil }
func (s *memStep) Undo(context.Context) error          { s.done = false; return nil }
func (s *memStep) Apply(context.Context) error {
	if s.applyErr != nil {
		return s.applyErr
	}
	s.done = true
	return nil
}

func useSteps(t *testing.T, steps ...framework.Step) {
	t.Helper()
	saved := setupSteps
	t.Cleanup(func() { setupSteps = saved })
	setupSteps = func() []framework.Step { return steps }
}

func TestSetupWithNoSteps(t *testing.T) {
	useSteps(t)
	for args, want := range map[string]string{
		"setup":           "Nothing to set up yet.",
		"setup --dry-run": "Nothing to set up yet.",
		"setup --undo":    "Nothing to undo yet.",
	} {
		code, out, _ := execute(t, strings.Fields(args)...)
		if code != 0 || !strings.Contains(out, want) {
			t.Errorf("%s: code=%d out=%q, want %q", args, code, out, want)
		}
	}
}

func TestSetupApplyDryRunAndUndo(t *testing.T) {
	a, b := &memStep{id: "a"}, &memStep{id: "b", done: true}
	useSteps(t, a, b)

	code, out, _ := execute(t, "setup", "--dry-run")
	if code != 0 || a.done || !strings.Contains(out, "Would do: Step a") || !strings.Contains(out, "Nothing was changed") {
		t.Fatalf("dry run: code=%d a.done=%v\n%s", code, a.done, out)
	}

	code, out, _ = execute(t, "setup", "--yes")
	if code != 0 || !a.done || !strings.Contains(out, "Your computer is ready.") {
		t.Fatalf("setup: code=%d a.done=%v\n%s", code, a.done, out)
	}

	code, out, _ = execute(t, "setup", "--yes")
	if code != 0 || !strings.Contains(out, "Everything was already set up.") {
		t.Fatalf("second setup: code=%d\n%s", code, out)
	}

	code, out, _ = execute(t, "setup", "--undo")
	if code != 0 || a.done || b.done || !strings.Contains(out, "2 change(s) undone") {
		t.Fatalf("undo: code=%d a=%v b=%v\n%s", code, a.done, b.done, out)
	}
}

func TestSetupFailureExitsNonZero(t *testing.T) {
	useSteps(t, &memStep{id: "a", applyErr: errors.New("no internet connection")})
	code, out, errOut := execute(t, "setup", "--yes")
	if code != 1 {
		t.Fatalf("exit code = %d, want 1", code)
	}
	if !strings.Contains(out, "no internet connection") || !strings.Contains(errOut, "creator setup --undo") {
		t.Fatalf("messages not clear:\nstdout: %s\nstderr: %s", out, errOut)
	}
	if strings.Contains(errOut, "Error:") {
		t.Fatalf("failure was reported twice:\n%s", errOut)
	}
}

// executeWithInput runs creator with stdin (the answer to "Make these changes?").
func executeWithInput(t *testing.T, input string, args ...string) (int, string, string) {
	t.Helper()
	tmp := t.TempDir()
	t.Setenv("HOME", tmp)
	t.Setenv("XDG_CONFIG_HOME", tmp)
	root := newRootCmd()
	root.SetIn(strings.NewReader(input))
	var out, errOut bytes.Buffer
	code := run(context.Background(), root, args, &out, &errOut)
	return code, out.String(), errOut.String()
}

func TestSetupShowsThePlanAndAsksFirst(t *testing.T) {
	a := &memStep{id: "a"}
	useSteps(t, a)
	code, out, _ := executeWithInput(t, "n\n", "setup")
	if code != 0 || a.done || !strings.Contains(out, "Would do: Step a") || !strings.Contains(out, "Make these changes? [y/N]") || !strings.Contains(out, "Nothing was changed.") {
		t.Fatalf("declined: code=%d a.done=%v\n%s", code, a.done, out)
	}
	code, out, _ = executeWithInput(t, "yes\n", "setup")
	if code != 0 || !a.done || !strings.Contains(out, "Your computer is ready.") {
		t.Fatalf("agreed: code=%d a.done=%v\n%s", code, a.done, out)
	}
}

func TestSetupWithoutATerminalNeedsYes(t *testing.T) {
	a := &memStep{id: "a"}
	useSteps(t, a)
	devnull, err := os.Open(os.DevNull)
	if err != nil {
		t.Fatal(err)
	}
	defer devnull.Close()
	root := newRootCmd()
	root.SetIn(devnull)
	var out, errOut bytes.Buffer
	code := run(context.Background(), root, []string{"setup"}, &out, &errOut)
	if code != 1 || a.done || !strings.Contains(errOut.String(), "creator setup --yes") {
		t.Fatalf("code=%d a.done=%v\nout: %s\nerr: %s", code, a.done, out.String(), errOut.String())
	}
}
