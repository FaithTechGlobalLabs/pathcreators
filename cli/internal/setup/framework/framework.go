// Package framework runs the steps behind "creator setup".
//
// Each step is a small, reversible change to the builder's computer (NFR-03,
// INS-07). Steps live in the steps package, one file each, and add themselves
// with Register from an init() function. This package decides the order,
// skips steps that are already done, and can undo everything.
package framework

import (
	"context"
	"errors"
	"fmt"
	"io"

	"github.com/faithtech/pathcreators/cli/internal/registry"
)

// Step is one reversible change made by "creator setup".
//
// Check, Apply and Undo must be safe to run more than once. Apply should
// leave the computer so that Check then reports done; Undo should put it back
// so that Check reports not done.
type Step interface {
	// ID is a short, stable, lower-case name such as "claude-settings".
	ID() string
	// Title is a plain-language description shown to the builder,
	// such as "Save your FaithTech settings for Claude Code".
	Title() string
	// Order sets when the step runs; lower numbers run first.
	Order() int
	// Check reports whether the step's change is already in place.
	Check(ctx context.Context) (done bool, err error)
	// Apply makes the change.
	Apply(ctx context.Context) error
	// Undo reverses the change.
	Undo(ctx context.Context) error
}

// Recorder is optional. A step that keeps a local record of what it changed implements it,
// and UndoAll asks it, instead of Check, whether there is anything to undo. Undo then works
// offline, and still after the builder edited the values since (Check would say "not done").
type Recorder interface {
	// HasRecord reports whether the step recorded a change that Undo can reverse.
	HasRecord(ctx context.Context) (bool, error)
}

// Previewer is optional: lines shown under a step that is about to run, saying exactly what
// it will change and anything the builder should know first (a dry run is the preview
// "creator setup" asks consent with).
type Previewer interface {
	Preview(ctx context.Context) ([]string, error)
}

var defaultRegistry = registry.New[Step]("setup step")

// Register adds a step to the list "creator setup" runs. It panics if the
// step's ID is empty or already used. Call it from an init() function.
func Register(s Step) { defaultRegistry.Register(s) }

// All returns every registered step, sorted by Order and then ID.
func All() []Step { return defaultRegistry.All() }

// Options control a run.
type Options struct {
	// DryRun lists what would happen without changing anything.
	DryRun bool
	// Out receives progress messages. Nil discards them.
	Out io.Writer
}

func (o Options) out() io.Writer {
	if o.Out == nil {
		return io.Discard
	}
	return o.Out
}

// Summary counts what a run did.
type Summary struct {
	// AlreadyDone lists steps whose Check reported done, so nothing was changed.
	AlreadyDone []string
	// Changed lists steps that were applied (or undone), or, in a dry run,
	// steps that would be.
	Changed []string
}

// StepError says which step failed and at what point.
type StepError struct {
	StepID string
	Title  string
	Phase  string // "check", "apply", "verify" or "undo"
	Err    error
}

func (e *StepError) Error() string {
	return fmt.Sprintf("step %q (%s) failed during %s: %v", e.StepID, e.Title, e.Phase, e.Err)
}

func (e *StepError) Unwrap() error { return e.Err }

// errNotApplied is reported when Apply returned no error but Check still
// says the step is not done.
var errNotApplied = errors.New("the change did not stick: the step still reports it is not done")

// Run checks each step in order and applies the ones that are not done yet.
// It stops at the first failure and returns a *StepError; steps before it
// stay applied, so the builder can fix the problem and run setup again.
func Run(ctx context.Context, steps []Step, opts Options) (Summary, error) {
	w := opts.out()
	var sum Summary
	for i, s := range steps {
		if err := ctx.Err(); err != nil {
			return sum, err
		}
		prefix := fmt.Sprintf("(%d/%d)", i+1, len(steps))

		done, err := s.Check(ctx)
		if err != nil {
			return sum, fail(w, s, "check", err)
		}
		if done {
			fmt.Fprintf(w, "%s Already done: %s\n", prefix, s.Title())
			sum.AlreadyDone = append(sum.AlreadyDone, s.ID())
			continue
		}
		if opts.DryRun {
			fmt.Fprintf(w, "%s Would do: %s\n", prefix, s.Title())
			if err := preview(ctx, w, s); err != nil {
				return sum, fail(w, s, "check", err)
			}
			sum.Changed = append(sum.Changed, s.ID())
			continue
		}

		fmt.Fprintf(w, "%s Doing: %s\n", prefix, s.Title())
		if err := s.Apply(ctx); err != nil {
			return sum, fail(w, s, "apply", err)
		}
		done, err = s.Check(ctx)
		if err == nil && !done {
			err = errNotApplied
		}
		if err != nil {
			return sum, fail(w, s, "verify", err)
		}
		sum.Changed = append(sum.Changed, s.ID())
	}
	return sum, nil
}

// UndoAll reverses steps in the opposite order to Run. Steps whose Check
// reports not done are skipped. Undo keeps going after a failure, so as much
// as possible is put back, and returns every failure joined together.
func UndoAll(ctx context.Context, steps []Step, opts Options) (Summary, error) {
	w := opts.out()
	var sum Summary
	var errs []error
	for i := len(steps) - 1; i >= 0; i-- {
		if err := ctx.Err(); err != nil {
			return sum, errors.Join(append(errs, err)...)
		}
		s := steps[i]
		var done bool
		var err error
		if r, ok := s.(Recorder); ok {
			done, err = r.HasRecord(ctx)
		} else {
			done, err = s.Check(ctx)
		}
		if err != nil {
			errs = append(errs, fail(w, s, "check", err))
			continue
		}
		if !done {
			fmt.Fprintf(w, "Nothing to undo: %s\n", s.Title())
			sum.AlreadyDone = append(sum.AlreadyDone, s.ID())
			continue
		}
		if opts.DryRun {
			fmt.Fprintf(w, "Would undo: %s\n", s.Title())
			sum.Changed = append(sum.Changed, s.ID())
			continue
		}
		fmt.Fprintf(w, "Undoing: %s\n", s.Title())
		if err := s.Undo(ctx); err != nil {
			errs = append(errs, fail(w, s, "undo", err))
			continue
		}
		sum.Changed = append(sum.Changed, s.ID())
	}
	return sum, errors.Join(errs...)
}

func preview(ctx context.Context, w io.Writer, s Step) error {
	p, ok := s.(Previewer)
	if !ok {
		return nil
	}
	lines, err := p.Preview(ctx)
	if err != nil {
		return err
	}
	for _, line := range lines {
		fmt.Fprintf(w, "      - %s\n", line)
	}
	return nil
}

func fail(w io.Writer, s Step, phase string, err error) error {
	fmt.Fprintf(w, "  This step did not work: %s\n  What went wrong: %v\n", s.Title(), err)
	return &StepError{StepID: s.ID(), Title: s.Title(), Phase: phase, Err: err}
}
