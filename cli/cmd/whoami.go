package cmd

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"

	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/signin"
	"github.com/spf13/cobra"
)

func init() { register(newWhoamiCmd) }

func newWhoamiCmd() *cobra.Command {
	var server string
	var asJSON bool
	cmd := &cobra.Command{
		Use:   "whoami",
		Short: "Show who this computer is signed in as, and for which team",
		Args:  cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			out, errOut := cmd.OutOrStdout(), cmd.ErrOrStderr()
			acct, err := openAccount(server)
			if err != nil {
				return err
			}
			cred, kind, err := acct.vault.Load(acct.server)
			if errors.Is(err, keychain.ErrNotFound) {
				fmt.Fprintf(errOut, "This computer isn't signed in to PathCreators (%s).\nRun: creator login\n", acct.server)
				return exitError{code: 1}
			}
			if err != nil {
				return err
			}
			me, err := acct.client.WhoAmI(cmd.Context(), cred.Token)
			switch {
			case errors.Is(err, signin.ErrUnauthorized):
				fmt.Fprintln(errOut, "Your sign-in isn't valid any more: it expired, you signed out elsewhere, or")
				fmt.Fprintln(errOut, "your team changed (for example you are no longer a builder).")
				fmt.Fprintln(errOut, "Run: creator login")
				return exitError{code: 1}
			case err != nil:
				fmt.Fprintf(errOut, "Couldn't check with PathCreators (%v).\n", err)
				fmt.Fprintln(errOut, "This is what was saved when you signed in:")
				printSaved(out, cred, acct.vault.Store.Describe(kind))
				return exitError{code: 1}
			}
			if asJSON {
				enc := json.NewEncoder(out)
				enc.SetIndent("", "  ")
				return enc.Encode(me)
			}
			fmt.Fprintf(out, "Signed in as  %s <%s>\n", plain(me.Builder.DisplayName), plain(me.Builder.Email))
			fmt.Fprintf(out, "Team          %s (%s)\n", plain(me.Team.Name), plain(me.Team.Status))
			fmt.Fprintf(out, "Event         %s\n", plain(me.Event.Name))
			fmt.Fprintf(out, "AI window     %s to %s\n", formatTime(me.Event.WindowOpensAt), formatTime(me.Event.WindowClosesAt))
			fmt.Fprintf(out, "Access ends   %s (follows changes to the event's window)\n", formatTime(me.AccessEndsAt))
			fmt.Fprintf(out, "Saved in      %s\n", acct.vault.Store.Describe(kind))
			fmt.Fprintf(out, "Server        %s\n", acct.server)
			if !me.AIAccess {
				fmt.Fprintln(out, "\nNote: AI access is off right now: you are not an active builder on an approved team.")
			}
			return nil
		},
	}
	cmd.Flags().StringVar(&server, "server", "", "the PathCreators address, if not the usual one")
	cmd.Flags().BoolVar(&asJSON, "json", false, "print the details as JSON, for other programs to read")
	return cmd
}

func printSaved(w io.Writer, cred signin.Credential, where string) {
	fmt.Fprintf(w, "  Signed in as  %s\n  Team          %s\n  Event         %s\n  Access ended  %s (as of sign-in)\n  Saved in      %s\n",
		plain(cred.Builder), plain(cred.Team), plain(cred.Event), formatTime(cred.AccessEndsAt), where)
}
