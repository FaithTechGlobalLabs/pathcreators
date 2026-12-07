package cmd

import (
	"errors"
	"fmt"

	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/signin"
	"github.com/spf13/cobra"
)

func init() { register(newLogoutCmd) }

func newLogoutCmd() *cobra.Command {
	var server string
	cmd := &cobra.Command{
		Use:     "logout",
		Aliases: []string{"sign-out", "signout"},
		Short:   "Sign this computer out of PathCreators (also: creator sign-out)",
		Long: `Sign this computer out of PathCreators.

Your builder token stops working on the server (when it can be reached) and
is removed from this computer's keychain or credentials file. Your setup is
kept: Claude Code stays set up, and works again after "creator login".
To remove PathCreators from this computer completely, run "creator uninstall".`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			out, errOut := cmd.OutOrStdout(), cmd.ErrOrStderr()
			acct, err := openAccount(server)
			if err != nil {
				return err
			}
			cred, _, err := acct.vault.Load(acct.server)
			if errors.Is(err, keychain.ErrNotFound) {
				fmt.Fprintln(out, "This computer isn't signed in. Nothing to do.")
				return nil
			}
			if err == nil {
				if err := acct.client.Logout(cmd.Context(), cred.Token); err != nil && !errors.Is(err, signin.ErrUnauthorized) {
					fmt.Fprintf(errOut, "Couldn't reach PathCreators to end the sign-in there (%v).\n", err)
					fmt.Fprintln(errOut, "It is removed from this computer anyway, and ends by itself when the event closes.")
				}
			}
			forgetSessionCache() // the cached team status goes with the sign-in (E06.S6)
			if err := acct.vault.Delete(acct.server); err != nil {
				return fmt.Errorf("couldn't remove the saved sign-in: %w", err)
			}
			fmt.Fprintln(out, "Signed out. Your builder token was removed from this computer.")
			fmt.Fprintln(out, "Your setup is kept. To sign in again, run: creator login")
			return nil
		},
	}
	cmd.Flags().StringVar(&server, "server", "", "the PathCreators address, if not the usual one")
	return cmd
}
