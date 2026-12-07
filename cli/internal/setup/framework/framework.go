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

	"github.com/estephanbe/pathcreators/cli/internal/registry"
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

// Remover is optional, for "creator uninstall". Remove takes away whatever is still on the
// computer from the step's change after its Undo has run, including when the step's record is
// missing or damaged (Undo needs the record; Remove recognises what is ours without it). It
// must be safe to run when there is nothing left, and must never take away what a successful
// Undo has just put back (RemoveOptions.Undone). It returns one plain-language line per thing
// removed (or, in a dry run, that it would remove).
type Remover interface {
	Remove(ctx context.Context, opts RemoveOptions) ([]string, error)
}

// RemoveOptions tell a Remover what has happened so far.
type RemoveOptions struct {
	// DryRun: change nothing, only say what would be removed.
	DryRun bool
	// Undone: the step's Undo has just succeeded, restoring what setup recorded. Only what is
	// unmistakably ours and still left (for example a helper the builder moved) may go.
	Undone bool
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
	Phase  string // "check", "apply", "verify", "undo" or "remove"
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
		done, err := hasRecord(ctx, s)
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

// RemoveAll is UndoAll for "creator uninstall": in reverse order it undoes each step's
// recorded change, then asks each Remover to clear whatever is left. It is meant for partial
// or damaged state: a record that can't be read, or an Undo that fails, is reported and the
// step's Remover still runs. It keeps going after failures and returns them all joined.
// Summary.Changed lists the steps that changed (or would change) something.
func RemoveAll(ctx context.Context, steps []Step, opts Options) (Summary, error) {
	w := opts.out()
	var sum Summary
	var errs []error
	for i := len(steps) - 1; i >= 0; i-- {
		if err := ctx.Err(); err != nil {
			return sum, errors.Join(append(errs, err)...)
		}
		s := steps[i]
		changed, undone := false, false
		recorded, err := hasRecord(ctx, s)
		_, canRemove := s.(Remover)
		var pending string // said only if the Remover then finds something
		switch {
		case err != nil && canRemove:
			pending = fmt.Sprintf("Can't read what setup recorded for: %s (%v). Removing what is recognisably ours instead.\n", s.Title(), err)
		case err != nil:
			errs = append(errs, fail(w, s, "check", err))
		case recorded && opts.DryRun:
			fmt.Fprintf(w, "Would undo: %s\n", s.Title())
			changed = true
		case recorded:
			fmt.Fprintf(w, "Undoing: %s\n", s.Title())
			if err := s.Undo(ctx); err != nil {
				if !canRemove {
					errs = append(errs, fail(w, s, "undo", err))
				} else {
					pending = fmt.Sprintf("  Undo didn't finish (%v). Removing what is recognisably ours instead.\n", err)
				}
			} else {
				changed, undone = true, true
			}
		}
		// In a dry run Undo hasn't happened, so a Remover would list what Undo is about to
		// put back; it is asked only when there is no record to undo from.
		if r, ok := s.(Remover); ok && !(opts.DryRun && changed) {
			lines, err := r.Remove(ctx, RemoveOptions{DryRun: opts.DryRun, Undone: undone})
			if len(lines) > 0 || err != nil {
				fmt.Fprint(w, pending)
			}
			verb := "Removed"
			if opts.DryRun {
				verb = "Would remove"
			}
			for _, line := range lines {
				fmt.Fprintf(w, "%s: %s\n", verb, line)
			}
			if err != nil {
				errs = append(errs, fail(w, s, "remove", err))
			}
			changed = changed || len(lines) > 0
		}
		if changed {
			sum.Changed = append(sum.Changed, s.ID())
		} else {
			sum.AlreadyDone = append(sum.AlreadyDone, s.ID())
		}
	}
	return sum, errors.Join(errs...)
}

func hasRecord(ctx context.Context, s Step) (bool, error) {
	if r, ok := s.(Recorder); ok {
		return r.HasRecord(ctx)
	}
	return s.Check(ctx)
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
