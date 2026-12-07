package cmd

import (
	"encoding/json"
	"errors"
	"fmt"
	"os"

	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
	"github.com/spf13/cobra"
)

// serverURLEnv is how Claude Code tells a headersHelper which MCP server it is connecting to
// (with CLAUDE_CODE_MCP_SERVER_NAME; read from Claude Code 2.1.332's headersHelper call).
const serverURLEnv = "CLAUDE_CODE_MCP_SERVER_URL"

func init() { register(newMCPHeadersCmd) }

// newMCPHeadersCmd is the headersHelper "creator setup" gives Claude Code for the PathCreators
// MCP servers (the design gateway, INS-05): it prints the HTTP headers that carry the builder
// token, as the JSON object Claude Code expects. Claude Code runs it when it connects, so the
// token stays in the keychain instead of in Claude Code's config file.
//
// It hands the token only to PathCreators' design gateway: Claude Code passes the server's URL
// in CLAUDE_CODE_MCP_SERVER_URL, and anything other than the design gateway setup registered
// (steps.DesignURL) is refused, so an MCP server that reuses this helper never gets the token.
func newMCPHeadersCmd() *cobra.Command {
	var server string
	cmd := &cobra.Command{
		Use:    "mcp-headers",
		Short:  "Print the sign-in headers Claude Code sends to PathCreators' MCP servers (keep secret)",
		Hidden: true,
		Long: `Print {"Authorization": "Bearer <builder token>"} for Claude Code's headersHelper
setting. Claude Code runs this when it connects to PathCreators' design gateway
(Mobbin inspiration). The token is a password: never paste it anywhere.

If you are not signed in, or your sign-in has ended, it prints nothing and
tells you to run "creator login".`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			errOut := cmd.ErrOrStderr()
			target := os.Getenv(serverURLEnv)
			if target == "" {
				fmt.Fprintln(errOut, "PathCreators: only Claude Code runs this, when it connects to PathCreators' design gateway (it says which server in "+serverURLEnv+"). Nothing was printed.")
				return exitError{code: 1}
			}
			want, err := steps.DesignURL(cmd.Context())
			if err != nil {
				fmt.Fprintf(errOut, "PathCreators: can't check where Claude Code is connecting (%v), so your sign-in wasn't given out. Run: creator doctor\n", err)
				return exitError{code: 1}
			}
			if !steps.SameDesignURL(target, want) {
				fmt.Fprintf(errOut, "PathCreators: Claude Code asked for your sign-in for %s, which isn't PathCreators' design gateway (%s). Nothing was sent. Run \"creator setup\" to repair it.\n", target, want)
				return exitError{code: 1}
			}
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
				fmt.Fprintf(errOut, "PathCreators: your sign-in ended on %s. To sign in again, run: creator login\n", formatTime(cred.ExpiresAt))
				return exitError{code: 1}
			}
			out, err := json.Marshal(map[string]string{"Authorization": "Bearer " + cred.Token})
			if err != nil {
				return err
			}
			_, err = fmt.Fprintln(cmd.OutOrStdout(), string(out))
			return err
		},
	}
	cmd.Flags().StringVar(&server, "server", "", "the PathCreators address, if not the usual one")
	return cmd
}
