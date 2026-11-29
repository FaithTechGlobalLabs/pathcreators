package cmd

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"

	"github.com/faithtech/pathcreators/cli/internal/config"
	"github.com/faithtech/pathcreators/cli/internal/keychain"
	"github.com/faithtech/pathcreators/cli/internal/signin"
	"github.com/spf13/cobra"
)

func init() { register(newLoginCmd) }

func newLoginCmd() *cobra.Command {
	var server string
	var noBrowser bool
	cmd := &cobra.Command{
		Use:   "login",
		Short: "Connect this computer to your PathCreators team",
		Long: `Connect this computer to your PathCreators team.

Creator shows a web address and a short code. Open the address in a browser
where you are signed in to PathCreators, check that the code matches, and
approve. You never type a password here.

Only builders on an approved team can connect. Your sign-in is saved in your
computer's keychain and lasts until your event's build window closes.`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			return runLogin(cmd.Context(), cmd.OutOrStdout(), cmd.ErrOrStderr(), server, noBrowser)
		},
	}
	cmd.Flags().StringVar(&server, "server", "", "the PathCreators address, if not the usual one (it is remembered)")
	cmd.Flags().BoolVar(&noBrowser, "no-browser", false, "don't open a browser; just show the address")
	return cmd
}

// runLogin is "creator login" (setup's sign-in step runs it too). A failure has already been
// explained on errOut when it returns an exitError.
func runLogin(ctx context.Context, out, errOut io.Writer, server string, noBrowser bool) error {
	acct, err := openAccount(server)
	if err != nil {
		return err
	}
	host, _ := os.Hostname()
	dc, err := acct.client.StartDevice(ctx, clientName(), host)
	if err != nil {
		fmt.Fprintf(errOut, "Creator couldn't start the sign-in: %v\n", err)
		fmt.Fprintln(errOut, "Check your internet connection and try again. If it keeps happening, tell an organiser.")
		return exitError{code: 1}
	}
	if err := checkDeviceCode(acct.server, dc); err != nil {
		return err
	}

	fmt.Fprintln(out, "To connect this computer to your PathCreators team:")
	fmt.Fprintln(out)
	fmt.Fprintf(out, "  1. Open    %s\n", plain(dc.VerificationURI))
	fmt.Fprintf(out, "  2. Check that the page shows this code:  %s\n", dc.UserCode)
	fmt.Fprintln(out, "  3. Approve it, if you started this sign-in yourself.")
	fmt.Fprintln(out)
	if !noBrowser && canOpenBrowser() {
		if openBrowser(dc.VerificationURIComplete) == nil {
			fmt.Fprintln(out, "Your browser should open now. If it doesn't, open the address above yourself.")
		} else {
			fmt.Fprintln(out, "Creator couldn't open a browser. Open the address above yourself.")
		}
	}
	fmt.Fprintf(out, "Waiting for you to approve (the code works for %d minutes; press Ctrl+C to stop)...\n", max(1, dc.ExpiresIn/60))

	tok, err := acct.client.WaitForToken(ctx, dc, signinSleep, nowFunc)
	switch {
	case err == nil:
	case errors.Is(err, signin.ErrDenied):
		fmt.Fprintln(errOut, "\nThe sign-in was not approved.")
		fmt.Fprintln(errOut, "Only builders on an approved team can connect a computer. Your team page")
		fmt.Fprintln(errOut, "shows whether you are one. If you denied it by mistake, run \"creator login\" again.")
		return exitError{code: 1}
	case errors.Is(err, signin.ErrExpired):
		fmt.Fprintln(errOut, "\nThe code expired before it was approved. Run \"creator login\" to get a new one.")
		return exitError{code: 1}
	case errors.Is(err, context.Canceled):
		fmt.Fprintln(errOut, "\nSign-in stopped. Nothing was saved.")
		return exitError{code: 130}
	default:
		fmt.Fprintf(errOut, "\nThe sign-in didn't finish: %v\n", err)
		return exitError{code: 1}
	}

	previous, _, prevErr := acct.vault.Load(acct.server)
	cred := signin.FromToken(acct.server, tok, nowFunc())
	kind, err := acct.vault.Save(cred)
	forgetSessionCache() // the team status cached for the last sign-in isn't this one's (E06.S6)
	if err != nil {
		// Don't leave a working token nobody holds.
		_ = acct.client.Logout(context.WithoutCancel(ctx), tok.AccessToken)
		return fmt.Errorf("signed in, but couldn't save the sign-in on this computer: %w", err)
	}
	if server != "" {
		if err := config.Save(acct.dir, config.Settings{Server: acct.server}); err != nil {
			fmt.Fprintf(errOut, "Note: couldn't remember %s for next time: %v\n", acct.server, err)
		}
	}
	if prevErr == nil && previous.Token != cred.Token {
		// The old sign-in on this computer is replaced: revoke it (best effort).
		_ = acct.client.Logout(ctx, previous.Token)
	}

	fmt.Fprintln(out)
	fmt.Fprintf(out, "Signed in as %s on team %s (%s).\n", plain(cred.Builder), plain(cred.Team), plain(cred.Event))
	fmt.Fprintf(out, "Your sign-in is saved in %s. AI access works until %s (your event's build window, plus a little).\n", acct.vault.Store.Describe(kind), formatTime(cred.AccessEndsAt))
	if kind == keychain.KindFile && os.Getenv(keychain.EnvStore) != string(keychain.KindFile) {
		fmt.Fprintln(out, "(This computer has no keychain Creator can use, so it saved a file only you can read.)")
	}
	return nil
}
