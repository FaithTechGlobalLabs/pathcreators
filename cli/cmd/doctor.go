package cmd

import (
	"encoding/json"
	"fmt"
	"io"
	"strings"

	"github.com/faithtech/pathcreators/cli/internal/doctor/framework"
	"github.com/spf13/cobra"
)

func init() { register(newDoctorCmd) }

// doctorChecks returns the checks to run. Tests replace it.
var doctorChecks = framework.All

var statusMarker = map[framework.Status]string{
	framework.OK:   "[ OK ]",
	framework.Warn: "[WARN]",
	framework.Fail: "[FAIL]",
}

func newDoctorCmd() *cobra.Command {
	var asJSON bool
	cmd := &cobra.Command{
		Use:   "doctor",
		Short: "Check that your computer is ready and everything works",
		Long: `Check that your computer is ready and everything works.

Doctor only looks; it never changes anything. Each line says OK, WARN
(worth a look, but not blocking) or FAIL (must be fixed), and tells you
how to fix anything that is wrong.`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			rep := framework.RunAll(cmd.Context(), doctorChecks())
			out := cmd.OutOrStdout()
			if asJSON {
				enc := json.NewEncoder(out)
				enc.SetIndent("", "  ")
				if err := enc.Encode(rep); err != nil {
					return err
				}
			} else {
				printReport(out, rep)
			}
			if rep.Overall == framework.Fail {
				return exitError{code: 1}
			}
			return nil
		},
	}
	cmd.Flags().BoolVar(&asJSON, "json", false, "print the results as JSON, for other programs to read")
	return cmd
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
