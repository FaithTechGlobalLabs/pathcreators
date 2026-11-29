package framework

import (
	"bytes"
	"context"
	"errors"
	"strings"
	"testing"
)

// removableStep is a fakeStep with a record (Recorder) that may be damaged, and a Remover.
type removableStep struct {
	*fakeStep
	recorded  bool
	recordErr error
	leftover  []string // what Remove finds
	removeErr error
	removed   bool
	sawUndone bool // what Remove was told about Undo
}

func (r *removableStep) HasRecord(context.Context) (bool, error) { return r.recorded, r.recordErr }

func (r *removableStep) Undo(ctx context.Context) error {
	if err := r.fakeStep.Undo(ctx); err != nil {
		return err
	}
	r.recorded = false
	return nil
}

func (r *removableStep) Remove(_ context.Context, opts RemoveOptions) ([]string, error) {
	*r.log = append(*r.log, "remove:"+r.id)
	r.sawUndone = opts.Undone
	if !opts.DryRun && r.removeErr == nil {
		r.removed = true
	}
	return r.leftover, r.removeErr
}

func TestRemoveAllUndoesThenCleansUpEvenWithDamagedRecords(t *testing.T) {
	var log []string
	fs := newSteps(&log, "a", "b", "c", "d")
	a := &removableStep{fakeStep: fs[0], recorded: true}                                                      // normal
	b := &removableStep{fakeStep: fs[1], recordErr: errors.New("damaged"), leftover: []string{"b's setting"}} // damaged record
	fs[2].undoErr = errors.New("disk full")
	c := &removableStep{fakeStep: fs[2], recorded: true, leftover: []string{"c's setting"}} // undo fails
	d := fs[3]                                                                              // no Recorder or Remover, not done
	var out bytes.Buffer
	sum, err := RemoveAll(context.Background(), []Step{a, b, c, d}, Options{Out: &out})
	if err != nil {
		t.Fatalf("Remover covered every failure, so no error expected: %v\n%s", err, out.String())
	}
	if got := joined(log); got != "check:d undo:c remove:c remove:b undo:a remove:a" {
		t.Fatalf("calls = %s", got)
	}
	if !a.sawUndone || b.sawUndone || c.sawUndone {
		t.Errorf("Undone should be true only after a successful Undo: a=%v b=%v c=%v", a.sawUndone, b.sawUndone, c.sawUndone)
	}
	if strings.Join(sum.Changed, ",") != "c,b,a" || !b.removed || !c.removed {
		t.Fatalf("summary %+v\n%s", sum, out.String())
	}
	for _, want := range []string{"Can't read what setup recorded", "Undo didn't finish (disk full)", "Removed: b's setting"} {
		if !strings.Contains(out.String(), want) {
			t.Errorf("output lacks %q:\n%s", want, out.String())
		}
	}
}

func TestRemoveAllDryRunChangesNothing(t *testing.T) {
	var log []string
	fs := newSteps(&log, "a", "b")
	a := &removableStep{fakeStep: fs[0], recorded: true, leftover: []string{"a's"}}
	b := &removableStep{fakeStep: fs[1], leftover: []string{"b's"}}
	var out bytes.Buffer
	sum, err := RemoveAll(context.Background(), []Step{a, b}, Options{Out: &out, DryRun: true})
	if err != nil || a.removed || b.removed || !a.recorded {
		t.Fatalf("dry run changed something: %v", err)
	}
	// a is undone (so its Remover isn't asked in a dry run), b has no record: Remove says.
	if got := joined(log); got != "remove:b" {
		t.Fatalf("calls = %s", got)
	}
	if !strings.Contains(out.String(), "Would undo: Title a") || !strings.Contains(out.String(), "Would remove: b's") || len(sum.Changed) != 2 {
		t.Fatalf("%+v\n%s", sum, out.String())
	}
}

func TestRemoveAllReportsFailuresAndKeepsGoing(t *testing.T) {
	var log []string
	fs := newSteps(&log, "a", "b")
	fs[1].undoErr = errors.New("no permission")
	fs[1].done = true
	a := &removableStep{fakeStep: fs[0], recorded: true, removeErr: errors.New("locked")}
	var out bytes.Buffer
	_, err := RemoveAll(context.Background(), []Step{a, fs[1]}, Options{Out: &out})
	var se *StepError
	if !errors.As(err, &se) || !strings.Contains(err.Error(), "no permission") || !strings.Contains(err.Error(), "locked") {
		t.Fatalf("err = %v", err)
	}
	if got := joined(log); got != "check:b undo:b undo:a remove:a" {
		t.Fatalf("calls = %s", got)
	}
}
