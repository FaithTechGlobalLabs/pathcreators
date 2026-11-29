package cmd

import (
	"bufio"
	"fmt"
	"io"
	"os"
	"strings"

	"github.com/faithtech/pathcreators/cli/internal/setup/framework"
	setupsteps "github.com/faithtech/pathcreators/cli/internal/setup/steps"
	"github.com/spf13/cobra"
)

func init() { register(newSetupCmd) }

// setupSteps returns the steps to run. Tests replace it.
var setupSteps = framework.All

func newSetupCmd() *cobra.Command {
	var dryRun, undo, yes, installClaude bool
	cmd := &cobra.Command{
		Use:   "setup",
		Short: "Get your computer ready for PathCreators",
		Long: `Get your computer ready for PathCreators.

Setup only changes what it needs to, and skips anything already done,
so it is safe to run again. Every change can be undone with:
  creator setup --undo

Setup first shows exactly what it will change and asks before changing
anything. To see the changes without being asked, run:
  creator setup --dry-run
To agree in advance (scripts), add --yes.

If Claude Code isn't installed, setup shows Anthropic's install steps. To
let setup run Anthropic's official installer for you, add
--install-claude-code.`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			out := cmd.OutOrStdout()
			steps := setupSteps()
			if len(steps) == 0 {
				if undo {
					fmt.Fprintln(out, "Nothing to undo yet.")
				} else {
					fmt.Fprintln(out, "Nothing to set up yet.")
				}
				return nil
			}
			setupsteps.Configure(setupsteps.Options{InstallClaudeCode: installClaude, Out: out})
			opts := framework.Options{DryRun: dryRun, Out: out}

			if undo {
				sum, err := framework.UndoAll(cmd.Context(), steps, opts)
				if err != nil {
					fmt.Fprintln(cmd.ErrOrStderr(), "\nSome changes could not be undone. The messages above say which ones.")
					return exitError{code: 1}
				}
				switch {
				case dryRun:
					fmt.Fprintf(out, "\nDry run: %d change(s) would be undone. Nothing was changed.\n", len(sum.Changed))
				default:
					fmt.Fprintf(out, "\nDone. %d change(s) undone.\n", len(sum.Changed))
				}
				return nil
			}

			if !dryRun && !yes {
				// The preview is the consent step: show it, then ask.
				fmt.Fprintln(out, "Setup will make these changes:")
				preview, err := framework.Run(cmd.Context(), steps, framework.Options{DryRun: true, Out: out})
				if err != nil {
					fmt.Fprintln(cmd.ErrOrStderr(), "\nSetup can't go ahead: the problem is shown above.")
					return exitError{code: 1}
				}
				if len(preview.Changed) == 0 {
					fmt.Fprintln(out, "\nEverything was already set up.")
					return nil
				}
				agreed, err := confirm(cmd.InOrStdin(), out)
				if err != nil {
					fmt.Fprintf(cmd.ErrOrStderr(), "\n%v\n", err)
					return exitError{code: 1}
				}
				if !agreed {
					fmt.Fprintln(out, "Nothing was changed.")
					return nil
				}
			}

			sum, err := framework.Run(cmd.Context(), steps, opts)
			if err != nil {
				fmt.Fprintln(cmd.ErrOrStderr(), "\nSetup stopped because a step did not work. Fix the problem above, then run \"creator setup\" again.")
				fmt.Fprintln(cmd.ErrOrStderr(), "Steps that already finished are kept. To undo them, run \"creator setup --undo\".")
				return exitError{code: 1}
			}
			switch {
			case dryRun:
				fmt.Fprintf(out, "\nDry run: %d step(s) would run. Nothing was changed.\n", len(sum.Changed))
			case len(sum.Changed) == 0:
				fmt.Fprintln(out, "\nEverything was already set up.")
			default:
				fmt.Fprintln(out, "\nYour computer is ready.")
			}
			return nil
		},
	}
	cmd.Flags().BoolVar(&dryRun, "dry-run", false, "show what would change, without changing anything")
	cmd.Flags().BoolVar(&undo, "undo", false, "undo every change setup made")
	cmd.Flags().BoolVarP(&yes, "yes", "y", false, "make the changes without asking first")
	cmd.Flags().BoolVar(&installClaude, "install-claude-code", false,
		"if Claude Code is missing, run Anthropic's official installer")
	return cmd
}

// confirm asks "Make these changes?" on a terminal. Anything but yes is no. Without a
// terminal to ask on, it refuses: the caller must agree with --yes.
func confirm(in io.Reader, out io.Writer) (bool, error) {
	if f, ok := in.(*os.File); ok {
		if !isTerminal(f) {
			return false, fmt.Errorf(`setup can't ask before changing things here (no terminal). Check the changes above, then run "creator setup --yes"`)
		}
	}
	fmt.Fprint(out, "\nMake these changes? [y/N] ")
	answer, _ := bufio.NewReader(in).ReadString('\n')
	switch strings.ToLower(strings.TrimSpace(answer)) {
	case "y", "yes":
		return true, nil
	}
	return false, nil
}

// isTerminal: a character device that isn't the null device (good enough to know whether a
// person can answer; no extra dependency).
func isTerminal(f *os.File) bool {
	info, err := f.Stat()
	if err != nil || info.Mode()&os.ModeCharDevice == 0 {
		return false
	}
	if null, err := os.Stat(os.DevNull); err == nil && os.SameFile(info, null) {
		return false
	}
	return true
}
