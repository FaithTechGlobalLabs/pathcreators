// Package cmd holds the commands of the creator terminal app.
//
// Each subcommand lives in its own file and registers itself with register()
// from init(), so the root command never lists them by hand.
package cmd

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/signal"

	"github.com/estephanbe/pathcreators/cli/internal/version"
	"github.com/spf13/cobra"
)

// newRootCmd builds the "creator" command with every registered subcommand.
func newRootCmd() *cobra.Command {
	root := &cobra.Command{
		Use:   "creator",
		Short: "Creator: build with your PathCreators team (runs Claude Code)",
		Long: `Creator is the PathCreators helper for builders. It runs Claude Code.

Type "creator" on its own to start building: it shows your team, the time
left tonight and your AI budget, checks that everything is ready (and fixes
what it can), then opens Claude Code in your team's code folder with the
FaithTech settings. Arguments after "--" go to Claude Code, for example
  creator -- --continue

Start with:
  creator             start building (opens Claude Code)
  creator login       connect this computer to your PathCreators team
  creator setup       get your computer ready (run it again to repair)
  creator doctor      check that everything works
  creator whoami      see who you are signed in as
  creator sign-out    sign this computer out, keeping the setup
  creator update      get the latest Creator
  creator uninstall   remove PathCreators from this computer

Inside Claude Code, type /team-status to see your AI budget and time left,
and /help-me to reach a person on the event team.`,
		Version:       version.Get().String(),
		SilenceUsage:  true,
		SilenceErrors: true,
		// "creator" on its own starts Claude Code (E06.S6); anything after "--" is for
		// Claude Code. Without "--", stray words are a mistyped command.
		Args: func(cmd *cobra.Command, args []string) error {
			if cmd.ArgsLenAtDash() == 0 {
				return nil
			}
			return cobra.NoArgs(cmd, args)
		},
		RunE: func(cmd *cobra.Command, args []string) error {
			return runLaunch(cmd, args)
		},
	}
	root.SetVersionTemplate("{{.Version}}\n")
	root.CompletionOptions.HiddenDefaultCmd = true
	for _, f := range factories {
		root.AddCommand(f())
	}
	return root
}

// exitError ends the program with a code after the command has already told
// the builder what went wrong, so Execute prints nothing more.
type exitError struct{ code int }

func (e exitError) Error() string { return fmt.Sprintf("exit status %d", e.code) }

// Execute runs creator with the program's arguments and returns the exit code.
func Execute() int {
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt)
	defer stop()
	return run(ctx, newRootCmd(), os.Args[1:], os.Stdout, os.Stderr)
}

func run(ctx context.Context, root *cobra.Command, args []string, stdout, stderr io.Writer) int {
	root.SetArgs(args)
	root.SetOut(stdout)
	root.SetErr(stderr)
	err := root.ExecuteContext(ctx)
	if err == nil {
		return 0
	}
	var ee exitError
	if errors.As(err, &ee) {
		return ee.code
	}
	fmt.Fprintf(stderr, "Error: %v\n", err)
	fmt.Fprintln(stderr, `Run "creator --help" to see what you can do.`)
	return 1
}
