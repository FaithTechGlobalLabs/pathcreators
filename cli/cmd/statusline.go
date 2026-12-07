package cmd

import (
	"fmt"
	"io"
	"os"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/launch"
	"github.com/spf13/cobra"
)

func init() { register(newStatusLineCmd) }

// newStatusLineCmd is Claude Code's status line command in Creator sessions (CRT-03):
// team · AI budget · time left · last deploy and the app's address · "runs Claude Code". It reads the shared cache,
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
			// Claude Code shows the line's colours; NO_COLOR turns them off.
			style := launch.Style{Color: os.Getenv("NO_COLOR") == ""}
			_, err := fmt.Fprintln(cmd.OutOrStdout(), launch.StatusLineIn(res, nowFunc(), style))
			return err
		},
	}
}
