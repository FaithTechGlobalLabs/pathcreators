package cmd

import (
	"errors"
	"fmt"

	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/spf13/cobra"
)

func init() { register(newTokenCmd) }

func newTokenCmd() *cobra.Command {
	var server string
	cmd := &cobra.Command{
		Use:   "token",
		Short: "Print your builder token (Claude Code uses this; keep it secret)",
		Long: `Print your builder token, for Claude Code's apiKeyHelper setting.

Claude Code runs this to get the key it sends to the PathCreators AI gateway.
The token is a password: never paste it anywhere. This is the only command
that ever prints it.

If you are not signed in, or your sign-in has ended, it prints nothing and
tells you to run "creator login".`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			errOut := cmd.ErrOrStderr()
			acct, err := openAccount(server)
			if err != nil {
				return err
			}
			cred, _, err := acct.vault.Load(acct.server)
			if errors.Is(err, keychain.ErrNotFound) {
				fmt.Fprintln(errOut, "PathCreators: this computer isn't signed in. Run: creator login")
				return exitError{code: 1}
			}
			if err != nil {
				fmt.Fprintf(errOut, "PathCreators: %v\n", err)
				return exitError{code: 1}
			}
			if cred.Expired(nowFunc()) {
				fmt.Fprintf(errOut, "PathCreators: your sign-in ended on %s (sign-ins end when your event's build window closes).\n", formatTime(cred.ExpiresAt))
				fmt.Fprintln(errOut, "To sign in again for a new event, run: creator login")
				return exitError{code: 1}
			}
			_, err = fmt.Fprintln(cmd.OutOrStdout(), cred.Token)
			return err
		},
	}
	cmd.Flags().StringVar(&server, "server", "", "the PathCreators address, if not the usual one")
	return cmd
}
