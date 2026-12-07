package cmd

import (
	"bufio"
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"

	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
	setupsteps "github.com/estephanbe/pathcreators/cli/internal/setup/steps"
	"github.com/spf13/cobra"
)

func init() { register(newSetupCmd) }

// setupSteps returns the steps to run. Tests replace it.
var setupSteps = framework.All

func newSetupCmd() *cobra.Command {
	var dryRun, undo, yes, installClaude, repair bool
	cmd := &cobra.Command{
		Use:   "setup",
		Short: "Get your computer ready for PathCreators (run it again to repair)",
		Long: `Get your computer ready for PathCreators.

Setup first lists exactly what it will change, then asks before changing
anything. It only changes what it needs to and skips anything already
done, so running it again never duplicates anything: on a healthy computer
it changes nothing. If something drifted (Claude Code's settings were
edited, creator moved, your sign-in ended), running it again repairs it.

  creator setup --dry-run   only list the changes
  creator setup --yes       list the changes and make them without asking (scripts)
  creator setup --repair    also recover from a damaged setup record
  creator setup --undo      undo every change setup made

If Claude Code isn't installed, setup shows Anthropic's install steps. To
let setup run Anthropic's official installer for you, add
--install-claude-code. "creator doctor" checks everything without changing
anything; "creator uninstall" removes PathCreators from this computer.`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			out, errOut := cmd.OutOrStdout(), cmd.ErrOrStderr()
			steps := setupSteps()
			if len(steps) == 0 {
				if undo {
					fmt.Fprintln(out, "Nothing to undo yet.")
				} else {
					fmt.Fprintln(out, "Nothing to set up yet.")
				}
				return nil
			}
			setupsteps.Configure(setupsteps.Options{
				InstallClaudeCode: installClaude,
				Out:               out,
				SignIn: func(ctx context.Context) error {
					if err := runLogin(ctx, out, errOut, "", false); err != nil {
						var ee exitError
						if errors.As(err, &ee) {
							return errors.New("the sign-in didn't finish (the reason is shown above)")
						}
						return err
					}
					return nil
				},
			})
			defer setupsteps.Configure(setupsteps.Options{})
			opts := framework.Options{DryRun: dryRun, Out: out}

			if undo {
				sum, err := framework.UndoAll(cmd.Context(), steps, opts)
				if err != nil {
					fmt.Fprintln(errOut, "\nSome changes could not be undone. The messages above say which ones.")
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

			if repair && !dryRun {
				moved, err := recoverSetupState()
				if err != nil {
					fmt.Fprintf(errOut, "Setup's record can't be read: %v\n", err)
					return exitError{code: 1}
				}
				if moved != "" {
					fmt.Fprintln(out, moved)
				}
			}

			// Every run lists its planned changes first (INS-07): this preview is what the
			// builder agrees to, or, with --yes, what they are shown before it happens.
			if repair {
				fmt.Fprintln(out, "Repair: checking each part of your setup. Anything that drifted will be fixed:")
			} else {
				fmt.Fprintln(out, "Setup will make these changes:")
			}
			preview, err := framework.Run(cmd.Context(), steps, framework.Options{DryRun: true, Out: out})
			if err != nil {
				fmt.Fprintln(errOut, "\nSetup can't go ahead: the problem is shown above.")
				return exitError{code: 1}
			}
			if len(preview.Changed) == 0 {
				fmt.Fprintln(out, "\nEverything was already set up. Nothing was changed.")
				return nil
			}
			if dryRun {
				fmt.Fprintf(out, "\nDry run: %d step(s) would run. Nothing was changed.\n", len(preview.Changed))
				return nil
			}
			if !yes {
				agreed, err := confirm(cmd.InOrStdin(), out)
				if err != nil {
					fmt.Fprintf(errOut, "\n%v\n", err)
					return exitError{code: 1}
				}
				if !agreed {
					fmt.Fprintln(out, "Nothing was changed.")
					return nil
				}
			}
			fmt.Fprintln(out)

			sum, err := framework.Run(cmd.Context(), steps, opts)
			if err != nil {
				fmt.Fprintln(errOut, "\nSetup stopped because a step did not work. Fix the problem above, then run \"creator setup\" again.")
				fmt.Fprintln(errOut, "Steps that already finished are kept. To undo them, run \"creator setup --undo\".")
				return exitError{code: 1}
			}
			switch {
			case len(sum.Changed) == 0:
				fmt.Fprintln(out, "\nEverything was already set up. Nothing was changed.")
			case repair:
				fmt.Fprintln(out, "\nRepaired. Your computer is ready.")
			default:
				fmt.Fprintln(out, "\nYour computer is ready.")
			}
			return nil
		},
	}
	cmd.Flags().BoolVar(&dryRun, "dry-run", false, "show what would change, without changing anything")
	cmd.Flags().BoolVar(&undo, "undo", false, "undo every change setup made")
	cmd.Flags().BoolVarP(&yes, "yes", "y", false, "make the changes without asking first (they are still listed)")
	cmd.Flags().BoolVar(&repair, "repair", false, "repair the setup, also recovering from a damaged setup record")
	cmd.Flags().BoolVar(&installClaude, "install-claude-code", false,
		"if Claude Code is missing, run Anthropic's official installer")
	cmd.MarkFlagsMutuallyExclusive("undo", "repair")
	return cmd
}

// recoverSetupState moves a damaged setup record aside (tests replace it).
var recoverSetupState = setupsteps.RecoverState

// confirm asks "Make these changes?" on a terminal. Anything but yes is no. Without a
// terminal to ask on, it refuses: the caller must agree with --yes.
func confirm(in io.Reader, out io.Writer) (bool, error) {
	return ask(in, out, "Make these changes?", "setup")
}

// ask asks question on a terminal; command names the creator command for the --yes hint.
func ask(in io.Reader, out io.Writer, question, command string) (bool, error) {
	if f, ok := in.(*os.File); ok {
		if !isTerminal(f) {
			return false, fmt.Errorf(`%s can't ask before changing things here (no terminal). Check the changes above, then run "creator %s --yes"`, command, command)
		}
	}
	fmt.Fprintf(out, "\n%s [y/N] ", question)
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
