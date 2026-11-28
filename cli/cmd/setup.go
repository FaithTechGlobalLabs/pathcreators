package cmd

import (
	"fmt"

	"github.com/faithtech/pathcreators/cli/internal/setup/framework"
	"github.com/spf13/cobra"
)

func init() { register(newSetupCmd) }

// setupSteps returns the steps to run. Tests replace it.
var setupSteps = framework.All

func newSetupCmd() *cobra.Command {
	var dryRun, undo bool
	cmd := &cobra.Command{
		Use:   "setup",
		Short: "Get your computer ready for PathCreators",
		Long: `Get your computer ready for PathCreators.

Setup only changes what it needs to, and skips anything already done,
so it is safe to run again. Every change can be undone with:
  creator setup --undo

To see what would change without changing anything, run:
  creator setup --dry-run`,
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
	return cmd
}
