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

	"github.com/faithtech/pathcreators/cli/internal/version"
	"github.com/spf13/cobra"
)

// newRootCmd builds the "creator" command with every registered subcommand.
func newRootCmd() *cobra.Command {
	root := &cobra.Command{
		Use:   "creator",
		Short: "Creator gets your computer ready to build with PathCreators",
		Long: `Creator is the PathCreators helper for builders.

It gets your computer ready, checks that everything works,
and helps you start building with Claude Code.

Start with:
  creator login       connect this computer to your PathCreators team
  creator setup       get your computer ready (run it again to repair)
  creator doctor      check that everything works
  creator whoami      see who you are signed in as
  creator sign-out    sign this computer out, keeping the setup
  creator uninstall   remove PathCreators from this computer`,
		Version:       version.Get().String(),
		SilenceUsage:  true,
		SilenceErrors: true,
		Args:          cobra.NoArgs,
		// For now, running "creator" on its own shows help. A later story
		// makes it start Claude Code with FaithTech settings.
		RunE: func(cmd *cobra.Command, _ []string) error {
			return cmd.Help()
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
