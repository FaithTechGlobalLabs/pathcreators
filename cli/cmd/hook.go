package cmd

import (
	"os"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/launch"
	"github.com/spf13/cobra"
)

func init() { register(newHookCmd) }

// hookGit runs git for the hooks' scope check (tests replace it).
var hookGit = launch.RunGit

// newHookCmd runs the FaithTech plugin's session hooks (CRT-05, CRT-09). It never fails the
// hook: any problem means no output and exit 0, so Claude Code carries on. Outside the team
// repository, with no live status, or outside the event window, it says nothing
// (launch.InScope). The stop time is recorded only for Creator sessions.
func newHookCmd() *cobra.Command {
	return &cobra.Command{
		Use:       "hook session-start|prompt|session-end",
		Short:     "Run a FaithTech plugin hook (Claude Code runs this)",
		Hidden:    true,
		Args:      cobra.ExactArgs(1),
		ValidArgs: []string{"session-start", "prompt", "session-end"},
		RunE: func(cmd *cobra.Command, args []string) error {
			in := launch.ReadHookInput(cmd.InOrStdin())
			out := cmd.OutOrStdout()
			switch args[0] {
			case "session-start":
				res, _ := sessionResult(cmd.Context(), 3*time.Second)
				if launch.InScope(cmd.Context(), in, res, nowFunc(), hookGit) {
					launch.SessionStart(out, in, res, nowFunc())
				}
			case "prompt":
				res, env := sessionResult(cmd.Context(), 2*time.Second)
				if env != nil && launch.InScope(cmd.Context(), in, res, nowFunc(), hookGit) {
					launch.Prompt(out, env.CacheDir, in, res, nowFunc())
				}
			case "session-end":
				if os.Getenv("PATHCREATORS_SESSION") != "creator" {
					return nil // plain claude: no session log
				}
				if dir, err := cacheDir(); err == nil {
					_ = launch.AppendSession(dir, launch.SessionRecord{Event: "stop", At: nowFunc().UTC(), Reason: in.Reason})
				}
			}
			return nil
		},
	}
}
