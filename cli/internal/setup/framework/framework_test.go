package framework

import (
	"bytes"
	"context"
	"errors"
	"strings"
	"testing"
)

// fakeStep records every call in a shared log and keeps its "done" state in memory.
type fakeStep struct {
	id, title  string
	order      int
	done       bool
	checkErr   error
	applyErr   error
	undoErr    error
	applyNoops bool // Apply succeeds but changes nothing
	log        *[]string
}

func (f *fakeStep) ID() string    { return f.id }
func (f *fakeStep) Title() string { return f.title }
func (f *fakeStep) Order() int    { return f.order }

func (f *fakeStep) Check(context.Context) (bool, error) {
	*f.log = append(*f.log, "check:"+f.id)
	return f.done, f.checkErr
}

func (f *fakeStep) Apply(context.Context) error {
	*f.log = append(*f.log, "apply:"+f.id)
	if f.applyErr != nil {
		return f.applyErr
	}
	if !f.applyNoops {
		f.done = true
	}
	return nil
}

func (f *fakeStep) Undo(context.Context) error {
	*f.log = append(*f.log, "undo:"+f.id)
	if f.undoErr != nil {
		return f.undoErr
	}
	f.done = false
	return nil
}

func newSteps(log *[]string, ids ...string) []*fakeStep {
	out := make([]*fakeStep, len(ids))
	for i, id := range ids {
		out[i] = &fakeStep{id: id, title: "Title " + id, order: i, log: log}
	}
	return out
}

func asSteps(fs []*fakeStep) []Step {
	out := make([]Step, len(fs))
	for i, f := range fs {
		out[i] = f
	}
	return out
}

func joined(log []string) string { return strings.Join(log, " ") }

func TestRunAppliesPendingSteps(t *testing.T) {
	var log []string
	fs := newSteps(&log, "a", "b", "c")
	fs[1].done = true
	var out bytes.Buffer

	sum, err := Run(context.Background(), asSteps(fs), Options{Out: &out})
	if err != nil {
		t.Fatalf("Run: %v", err)
	}
	want := "check:a apply:a check:a check:b check:c apply:c check:c"
	if joined(log) != want {
		t.Fatalf("calls = %q\nwant    %q", joined(log), want)
	}
	if strings.Join(sum.Changed, ",") != "a,c" || strings.Join(sum.AlreadyDone, ",") != "b" {
		t.Fatalf("summary = %+v", sum)
	}
	for _, s := range []string{"(1/3) Doing: Title a", "(2/3) Already done: Title b", "(3/3) Doing: Title c"} {
		if !strings.Contains(out.String(), s) {
			t.Errorf("output missing %q:\n%s", s, out.String())
		}
	}
}

func TestRunDryRunChangesNothing(t *testing.T) {
	var log []string
	fs := newSteps(&log, "a", "b")
	fs[0].done = true
	var out bytes.Buffer

	sum, err := Run(context.Background(), asSteps(fs), Options{DryRun: true, Out: &out})
	if err != nil {
		t.Fatalf("Run: %v", err)
	}
	if strings.Contains(joined(log), "apply") {
		t.Fatalf("dry run applied a step: %q", joined(log))
	}
	if fs[1].done {
		t.Fatal("dry run changed step state")
	}
	if strings.Join(sum.Changed, ",") != "b" {
		t.Fatalf("Changed = %v, want [b]", sum.Changed)
	}
	if !strings.Contains(out.String(), "Would do: Title b") || !strings.Contains(out.String(), "Already done: Title a") {
		t.Fatalf("unexpected output:\n%s", out.String())
	}
}

func TestRunStopsAtFirstFailure(t *testing.T) {
	boom := errors.New("disk is full")
	cases := map[string]struct {
		break_    func(*fakeStep)
		phase     string
		wantCalls string
	}{
		"apply fails": {func(f *fakeStep) { f.applyErr = boom }, "apply", "check:a apply:a check:a check:b apply:b"},
		"check fails": {func(f *fakeStep) { f.checkErr = boom }, "check", "check:a apply:a check:a check:b"},
		"apply does not stick": {func(f *fakeStep) { f.applyNoops = true }, "verify",
			"check:a apply:a check:a check:b apply:b check:b"},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			var log []string
			fs := newSteps(&log, "a", "b", "c")
			tc.break_(fs[1])
			var out bytes.Buffer

			sum, err := Run(context.Background(), asSteps(fs), Options{Out: &out})
			var se *StepError
			if !errors.As(err, &se) {
				t.Fatalf("err = %v, want *StepError", err)
			}
			if se.StepID != "b" || se.Phase != tc.phase {
				t.Fatalf("StepError = %+v, want step b phase %s", se, tc.phase)
			}
			if joined(log) != tc.wantCalls {
				t.Fatalf("calls = %q\nwant    %q", joined(log), tc.wantCalls)
			}
			if strings.Join(sum.Changed, ",") != "a" {
				t.Fatalf("Changed = %v, want [a]", sum.Changed)
			}
			if !strings.Contains(out.String(), "This step did not work: Title b") {
				t.Fatalf("output lacks a clear failure message:\n%s", out.String())
			}
		})
	}
}

func TestRunStopsWhenContextCancelled(t *testing.T) {
	var log []string
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	_, err := Run(ctx, asSteps(newSteps(&log, "a")), Options{})
	if !errors.Is(err, context.Canceled) || len(log) != 0 {
		t.Fatalf("err = %v, calls = %v; want context.Canceled and no calls", err, log)
	}
}

func TestUndoAllRunsInReverseOrder(t *testing.T) {
	var log []string
	fs := newSteps(&log, "a", "b", "c")
	fs[0].done, fs[2].done = true, true // b was never applied

	sum, err := UndoAll(context.Background(), asSteps(fs), Options{})
	if err != nil {
		t.Fatalf("UndoAll: %v", err)
	}
	want := "check:c undo:c check:b check:a undo:a"
	if joined(log) != want {
		t.Fatalf("calls = %q\nwant    %q", joined(log), want)
	}
	if strings.Join(sum.Changed, ",") != "c,a" || fs[0].done || fs[2].done {
		t.Fatalf("summary = %+v, done a=%v c=%v", sum, fs[0].done, fs[2].done)
	}
}

func TestUndoAllDryRun(t *testing.T) {
	var log []string
	fs := newSteps(&log, "a")
	fs[0].done = true
	var out bytes.Buffer
	if _, err := UndoAll(context.Background(), asSteps(fs), Options{DryRun: true, Out: &out}); err != nil {
		t.Fatal(err)
	}
	if !fs[0].done || strings.Contains(joined(log), "undo:") {
		t.Fatalf("dry run undid a step: %q", joined(log))
	}
	if !strings.Contains(out.String(), "Would undo: Title a") {
		t.Fatalf("output = %q", out.String())
	}
}

func TestUndoAllKeepsGoingAfterFailure(t *testing.T) {
	var log []string
	fs := newSteps(&log, "a", "b", "c")
	for _, f := range fs {
		f.done = true
	}
	fs[1].undoErr = errors.New("file is locked")

	_, err := UndoAll(context.Background(), asSteps(fs), Options{})
	var se *StepError
	if !errors.As(err, &se) || se.StepID != "b" || se.Phase != "undo" {
		t.Fatalf("err = %v, want StepError for b/undo", err)
	}
	if want := "check:c undo:c check:b undo:b check:a undo:a"; joined(log) != want {
		t.Fatalf("calls = %q\nwant    %q", joined(log), want)
	}
}

func TestDefaultRegistry(t *testing.T) {
	// The default registry is global; use IDs no real step will ever have.
	var log []string
	Register(&fakeStep{id: "zz-test-late", title: "late", order: 1 << 30, log: &log})
	Register(&fakeStep{id: "zz-test-early", title: "early", order: -1 << 30, log: &log})

	all := All()
	if all[0].ID() != "zz-test-early" || all[len(all)-1].ID() != "zz-test-late" {
		t.Fatalf("All() not sorted by Order: first %q, last %q", all[0].ID(), all[len(all)-1].ID())
	}
	defer func() {
		if recover() == nil {
			t.Fatal("duplicate Register did not panic")
		}
	}()
	Register(&fakeStep{id: "zz-test-late", log: &log})
}

type recordedStep struct {
	memStepForRecorder
	recorded bool
	undone   bool
}

type memStepForRecorder struct{}

func (memStepForRecorder) ID() string                          { return "recorded" }
func (memStepForRecorder) Title() string                       { return "A recorded step" }
func (memStepForRecorder) Order() int                          { return 0 }
func (memStepForRecorder) Check(context.Context) (bool, error) { return false, errors.New("offline") }
func (memStepForRecorder) Apply(context.Context) error         { return nil }

func (r *recordedStep) Undo(context.Context) error { r.undone = true; return nil }
func (r *recordedStep) HasRecord(context.Context) (bool, error) {
	return r.recorded, nil
}
func (r *recordedStep) Preview(context.Context) ([]string, error) {
	return []string{"change X", "then Y"}, nil
}

func TestUndoAllAsksARecorderNotCheck(t *testing.T) {
	s := &recordedStep{recorded: true}
	sum, err := UndoAll(context.Background(), []Step{s}, Options{})
	if err != nil || !s.undone || len(sum.Changed) != 1 {
		t.Fatalf("undo with a record: err=%v undone=%v sum=%+v", err, s.undone, sum)
	}
	s = &recordedStep{}
	if _, err := UndoAll(context.Background(), []Step{s}, Options{}); err != nil || s.undone {
		t.Fatalf("undo without a record: err=%v undone=%v", err, s.undone)
	}
}

func TestDryRunShowsThePreview(t *testing.T) {
	var out bytes.Buffer
	s := &previewOnly{}
	if _, err := Run(context.Background(), []Step{s}, Options{DryRun: true, Out: &out}); err != nil {
		t.Fatal(err)
	}
	if !strings.Contains(out.String(), "      - change X\n      - then Y") {
		t.Fatalf("preview missing:\n%s", out.String())
	}
}

type previewOnly struct{ recordedStep }

func (*previewOnly) Check(context.Context) (bool, error) { return false, nil }
