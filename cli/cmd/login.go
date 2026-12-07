package cmd

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/signin"
	"github.com/spf13/cobra"
)

func init() { register(newLoginCmd) }

func newLoginCmd() *cobra.Command {
	var server string
	var noBrowser, yes bool
	cmd := &cobra.Command{
		Use:   "login",
		Short: "Connect this computer to your PathCreators team",
		Long: `Connect this computer to your PathCreators team.

Creator shows a web address and a short code. Open the address in a browser
where you are signed in to PathCreators, check that the code matches, and
approve. You never type a password here.

Only builders on an approved team can connect. Your sign-in is saved in your
computer's keychain and lasts until your event's build window closes.

--server connects to another PathCreators address. Creator shows it and asks
first (or needs --yes when there is no terminal to ask on), because that server
receives every Claude Code request from this computer.`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			if server != "" {
				if err := confirmServer(cmd.InOrStdin(), cmd.OutOrStdout(), cmd.ErrOrStderr(), server, yes); err != nil {
					return err
				}
			}
			return runLogin(cmd.Context(), cmd.OutOrStdout(), cmd.ErrOrStderr(), server, noBrowser)
		},
	}
	cmd.Flags().StringVar(&server, "server", "", "the PathCreators address, if not the usual one (it is remembered)")
	cmd.Flags().BoolVar(&noBrowser, "no-browser", false, "don't open a browser; just show the address")
	cmd.Flags().BoolVarP(&yes, "yes", "y", false, "use the --server address without asking")
	return cmd
}

// confirmServer refuses, in a release build, a --server address that isn't built in or
// local (config.CheckServer). In a development build it shows any other address and asks
// before using it (F-05, threat model): the new server becomes the AI gateway, sees every
// prompt and picks the repository setup clones, so a phishing message must not be able to
// switch it silently. An address on this computer (local development) isn't asked about.
// Without a terminal it refuses unless --yes was given.
func confirmServer(in io.Reader, out, errOut io.Writer, raw string, yes bool) error {
	// A release build refuses any server that isn't built in or local, --yes or not (R-03);
	// only a development build gets this far with another one, and is asked.
	server, err := config.CheckServer(raw)
	if err != nil {
		return err
	}
	if config.IsDefaultServer(server) || config.IsLocal(server) {
		return nil
	}
	fmt.Fprintf(errOut, "Creator will connect to %s, not the usual PathCreators address (%s).\n", plain(server), config.DefaultServer)
	fmt.Fprintln(errOut, "That server will receive every Claude Code request from this computer and choose")
	fmt.Fprintln(errOut, "the code setup downloads. Only continue if an organiser gave you this address.")
	if yes {
		return nil
	}
	if f, ok := in.(*os.File); ok && !isTerminal(f) {
		fmt.Fprintf(errOut, "There is no terminal to ask on, so nothing changed. If you trust it, run \"creator login --server %s --yes\".\n", plain(server))
		return exitError{code: 1}
	}
	agreed, err := ask(in, out, "Use "+plain(server)+"?", "login")
	if err != nil {
		return err
	}
	if !agreed {
		fmt.Fprintln(errOut, "Nothing changed.")
		return exitError{code: 1}
	}
	return nil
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
