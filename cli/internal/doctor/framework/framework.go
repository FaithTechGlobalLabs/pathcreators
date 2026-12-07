// Package framework runs the checks behind "creator doctor".
//
// Each check looks at one thing on the builder's computer and reports OK,
// Warn or Fail with a plain-language message and, when something is wrong,
// a hint on how to fix it. Checks live in the checks package, one file each,
// and add themselves with Register from an init() function.
package framework

import (
	"context"
	"fmt"

	"github.com/estephanbe/pathcreators/cli/internal/registry"
)

// Status is the outcome of a check. Higher values are worse.
type Status int

// Possible statuses, from best to worst. Skip is below OK: the check doesn't apply here
// (for example the server doesn't offer what it looks at yet), so it never worsens Overall.
const (
	OK Status = iota
	Warn
	Fail

	Skip Status = -1
)

// String returns "skip", "ok", "warn" or "fail".
func (s Status) String() string {
	switch s {
	case Skip:
		return "skip"
	case OK:
		return "ok"
	case Warn:
		return "warn"
	case Fail:
		return "fail"
	default:
		return fmt.Sprintf("Status(%d)", int(s))
	}
}

// MarshalText makes a Status appear as "skip", "ok", "warn" or "fail" in JSON.
func (s Status) MarshalText() ([]byte, error) { return []byte(s.String()), nil }

// Result is what a check found.
type Result struct {
	Status Status `json:"status"`
	// Message explains the finding in plain words.
	Message string `json:"message"`
	// Fix, when set, tells the builder what to do about a Warn or Fail.
	Fix string `json:"fix,omitempty"`
}

// Check looks at one thing on the builder's computer.
//
// Checks that need the network should bound their own calls (a few seconds), so that one
// unreachable service never holds up the whole report, and must never print a secret.
type Check interface {
	// ID is a short, stable, lower-case name such as "platform".
	ID() string
	// Title is a short plain-language label such as "Computer type".
	Title() string
	// Order sets when the check runs; lower numbers run first.
	Order() int
	// Run performs the check. It must not change anything on the computer.
	Run(ctx context.Context) Result
}

var defaultRegistry = registry.New[Check]("doctor check")

// Register adds a check to the list "creator doctor" runs. It panics if the
// check's ID is empty or already used. Call it from an init() function.
func Register(c Check) { defaultRegistry.Register(c) }

// All returns every registered check, sorted by Order and then ID.
func All() []Check { return defaultRegistry.All() }

// CheckResult is one check's result together with its name.
type CheckResult struct {
	ID    string `json:"id"`
	Title string `json:"title"`
	Result
}

// Report is the outcome of running a list of checks.
type Report struct {
	// Overall is the worst status of any check, or OK when there are none.
	Overall Status        `json:"overall"`
	Checks  []CheckResult `json:"checks"`
}

// Count returns how many checks ended with status s.
func (r Report) Count(s Status) int {
	n := 0
	for _, c := range r.Checks {
		if c.Status == s {
			n++
		}
	}
	return n
}

// RunAll runs every check in the given order and collects the results.
// A check that panics is reported as Fail instead of crashing the program.
func RunAll(ctx context.Context, checks []Check) Report {
	rep := Report{Overall: OK, Checks: make([]CheckResult, 0, len(checks))}
	for _, c := range checks {
		res := runOne(ctx, c)
		rep.Checks = append(rep.Checks, CheckResult{ID: c.ID(), Title: c.Title(), Result: res})
		rep.Overall = max(rep.Overall, res.Status)
	}
	return rep
}

func runOne(ctx context.Context, c Check) (res Result) {
	defer func() {
		if p := recover(); p != nil {
			res = Result{
				Status:  Fail,
				Message: fmt.Sprintf("This check stopped unexpectedly: %v", p),
				Fix:     "This is a problem in creator itself. Please tell the FaithTech team.",
			}
		}
	}()
	if err := ctx.Err(); err != nil {
		return Result{Status: Fail, Message: "This check was stopped before it could run."}
	}
	return c.Run(ctx)
}
