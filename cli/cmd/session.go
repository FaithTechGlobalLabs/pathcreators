package cmd

import (
	"encoding/json"
	"fmt"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/launch"
	"github.com/spf13/cobra"
)

func init() { register(newSessionCmd) }

// newSessionCmd prints the team's status for this session: what /team-status shows inside
// Claude Code (team, time left, AI budget, live app). Cached: at most one request a minute.
func newSessionCmd() *cobra.Command {
	var asJSON, command bool
	cmd := &cobra.Command{
		Use:   "session",
		Short: "Show your team, time left tonight, AI budget and live app",
		Long: `Show your team's status for tonight: time left, AI budget used, and your live app.

Inside Claude Code, /team-status shows the same. The numbers are at most a minute old.`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			res, _ := sessionResult(cmd.Context(), 4*time.Second)
			out := cmd.OutOrStdout()
			if asJSON {
				if res.Status == nil {
					fmt.Fprintln(cmd.ErrOrStderr(), launch.CommandBlock(res, nowFunc()))
					return exitError{code: 1}
				}
				enc := json.NewEncoder(out)
				enc.SetIndent("", "  ")
				return enc.Encode(res.Status)
			}
			fmt.Fprintln(out, launch.CommandBlock(res, nowFunc()))
			if res.Status == nil && !command {
				return exitError{code: 1}
			}
			return nil
		},
	}
	cmd.Flags().BoolVar(&asJSON, "json", false, "print the status as JSON, for other programs to read")
	cmd.Flags().BoolVar(&command, "command", false, "for /team-status inside Claude Code: always exit 0")
	_ = cmd.Flags().MarkHidden("command")
	return cmd
}
