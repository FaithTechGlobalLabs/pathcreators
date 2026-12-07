package cmd

import (
	"encoding/json"
	"fmt"
	"io"
	"strings"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/version"
	"github.com/spf13/cobra"
)

func init() { register(newDoctorCmd) }

// doctorChecks returns the checks to run. Tests replace it.
var doctorChecks = framework.All

var statusMarker = map[framework.Status]string{
	framework.Skip: "[SKIP]",
	framework.OK:   "[ OK ]",
	framework.Warn: "[WARN]",
	framework.Fail: "[FAIL]",
}

func newDoctorCmd() *cobra.Command {
	var asJSON bool
	send := &sendOptions{}
	cmd := &cobra.Command{
		Use:   "doctor",
		Short: "Check that your computer is ready and everything works",
		Long: `Check that your computer is ready and everything works.

Doctor only looks; it never changes anything. Each line says OK, WARN
(worth a look, but not blocking), FAIL (must be fixed) or SKIP (doesn't
apply here yet), and tells you how to fix anything that is wrong. Most
problems are fixed by running "creator setup" again.

It checks your sign-in and the AI gateway with the PathCreators server,
your team's AI quota, Claude Code and its settings, and this computer's
keychain. Add --send to send the report to your event's organisers with
a help request (--message says what went wrong), or --json to print it
for other programs.`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			rep := framework.RunAll(cmd.Context(), doctorChecks())
			out := cmd.OutOrStdout()
			if asJSON {
				enc := json.NewEncoder(out)
				enc.SetIndent("", "  ")
				if err := enc.Encode(jsonReport{Creator: version.Get().Version, Report: rep}); err != nil {
					return err
				}
			} else {
				printReport(out, rep)
			}
			if send.send {
				if err := send.sendReport(cmd, rep); err != nil {
					return err
				}
			}
			if rep.Overall == framework.Fail {
				return exitError{code: 1}
			}
			return nil
		},
	}
	cmd.Flags().BoolVar(&asJSON, "json", false, "print the results as JSON, for other programs to read")
	addSendFlags(cmd, send)
	return cmd
}

// jsonReport is "creator doctor --json": the report plus which Creator made it (for help
// requests).
type jsonReport struct {
	Creator string `json:"creator_version"`
	framework.Report
}

func printReport(w io.Writer, rep framework.Report) {
	if len(rep.Checks) == 0 {
		fmt.Fprintln(w, "No checks to run yet.")
		return
	}
	fmt.Fprintln(w, "Checking your computer...")
	fmt.Fprintln(w)
	indent := strings.Repeat(" ", len(statusMarker[framework.OK])+1)
	for _, c := range rep.Checks {
		fmt.Fprintf(w, "%s %s: %s\n", statusMarker[c.Status], c.Title, c.Message)
		if c.Fix != "" {
			fmt.Fprintf(w, "%sHow to fix: %s\n", indent, c.Fix)
		}
	}
	fmt.Fprintln(w)
	switch rep.Overall {
	case framework.OK:
		fmt.Fprintln(w, "All checks passed.")
	case framework.Warn:
		fmt.Fprintf(w, "%d warning(s). Nothing is blocking you, but have a look at the WARN lines above.\n", rep.Count(framework.Warn))
	default:
		fmt.Fprintf(w, "%d check(s) failed. Fix the FAIL lines above, then run \"creator doctor\" again.\n", rep.Count(framework.Fail))
	}
}
