package cmd

import (
	"fmt"
	"io"
	"time"

	"github.com/faithtech/pathcreators/cli/internal/launch"
	"github.com/spf13/cobra"
)

func init() { register(newStatusLineCmd) }

// newStatusLineCmd is Claude Code's status line command in Creator sessions (CRT-03):
// team · AI budget · time left · last deploy · "runs Claude Code". It reads the shared cache,
// so the server is asked at most once a minute however often Claude Code refreshes.
func newStatusLineCmd() *cobra.Command {
	return &cobra.Command{
		Use:    "statusline",
		Short:  "Print the PathCreators status line (Claude Code runs this)",
		Hidden: true,
		Args:   cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			_, _ = io.Copy(io.Discard, io.LimitReader(cmd.InOrStdin(), 1<<20)) // Claude Code's session JSON: not needed
			res, _ := sessionResult(cmd.Context(), 2*time.Second)
			_, err := fmt.Fprintln(cmd.OutOrStdout(), launch.StatusLine(res, nowFunc()))
			return err
		},
	}
}
