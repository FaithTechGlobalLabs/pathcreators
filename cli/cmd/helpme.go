package cmd

import (
	"fmt"
	"io"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/launch"
	"github.com/estephanbe/pathcreators/cli/internal/version"
	"github.com/spf13/cobra"
)

func init() { register(newHelpMeCmd) }

// newHelpMeCmd is /help-me inside Claude Code (CRT-04): it sends a help request with the
// doctor report to the event's organisers (E11.S2's API, the same as "creator doctor --send"),
// and shows how else to reach a person, the report, and recent session metadata (CRT-09).
func newHelpMeCmd() *cobra.Command {
	var send, command bool
	var message string
	cmd := &cobra.Command{
		Use:   "help-me",
		Short: "Get help from the event team (sends a help request with a report of your setup)",
		Long: `Get help from a person on the event team.

Shows where to ask for help, and a report of this computer's setup (the same
checks as "creator doctor", and when your recent Creator sessions started and
stopped). With --send, the report goes to your event's organisers as a help
request, as "creator doctor --send" does. It never includes your access key,
your prompts or your code. Inside Claude Code, type /help-me: it sends.`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			out := cmd.OutOrStdout()
			res, env := sessionResult(cmd.Context(), 3*time.Second)
			printHelp(out, res)
			fmt.Fprintln(out)
			rep := framework.RunAll(cmd.Context(), doctorChecks())
			fmt.Fprintf(out, "Report (Creator %s)\n", version.Get().Version)
			printReport(indentWriter(out), rep)
			if env != nil {
				if recent := launch.ReadSessions(env.CacheDir, 5); len(recent) > 0 {
					fmt.Fprintln(out, "\nRecent Creator sessions (times and checks only)")
					for _, r := range recent {
						fmt.Fprintf(out, "  %s  %-16s %s\n", r.At.Local().Format("15:04"), r.Event, sessionSummary(r))
					}
				}
			}
			if !send {
				return nil
			}
			err := (&sendOptions{send: true, message: message}).sendReport(cmd, rep)
			if command {
				return nil // inside Claude Code: the outcome is in the text above
			}
			return err
		},
	}
	cmd.Flags().BoolVar(&send, "send", false, "send the report to your event's organisers with a help request")
	cmd.Flags().StringVar(&message, "message", "", "with --send: say what you were trying to do and what went wrong")
	cmd.Flags().BoolVar(&command, "command", false, "for /help-me inside Claude Code: always exit 0")
	_ = cmd.Flags().MarkHidden("command")
	return cmd
}

func printHelp(w io.Writer, res launch.Result) {
	fmt.Fprintln(w, "How to get help")
	if res.Status != nil && res.Status.TeamPageURL != "" {
		fmt.Fprintf(w, "  1. Open your team page and press Get help:\n     %s\n", res.Status.TeamPageURL)
	} else {
		fmt.Fprintln(w, "  1. Open your team page on PathCreators and press Get help.")
	}
	fmt.Fprintln(w, "  2. Or ask an organiser in the room, and show them the report below.")
	fmt.Fprintln(w, "  3. To send the report with a help request from a terminal, run:")
	fmt.Fprintln(w, "     creator doctor --send")
}

func sessionSummary(r launch.SessionRecord) string {
	switch r.Event {
	case "stop":
		return r.Reason
	default:
		bad := ""
		for id, o := range r.Preflight {
			if o == launch.Warn || o == launch.Fail {
				bad += " " + id + "=" + string(o)
			}
		}
		if bad == "" {
			bad = " all checks ok"
		}
		return fmt.Sprintf("plugin %s;%s", r.PluginVersion, bad)
	}
}

type indented struct{ w io.Writer }

func (i indented) Write(p []byte) (int, error) {
	start := 0
	for j, b := range p {
		if b == '\n' {
			if _, err := fmt.Fprintf(i.w, "  %s\n", p[start:j]); err != nil {
				return 0, err
			}
			start = j + 1
		}
	}
	if start < len(p) {
		if _, err := fmt.Fprintf(i.w, "  %s", p[start:]); err != nil {
			return 0, err
		}
	}
	return len(p), nil
}

func indentWriter(w io.Writer) io.Writer { return indented{w} }
