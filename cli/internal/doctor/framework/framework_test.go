package framework

import (
	"context"
	"encoding/json"
	"strings"
	"testing"
)

type fakeCheck struct {
	id    string
	order int
	res   Result
	panic bool
}

func (f fakeCheck) ID() string    { return f.id }
func (f fakeCheck) Title() string { return "Title " + f.id }
func (f fakeCheck) Order() int    { return f.order }
func (f fakeCheck) Run(context.Context) Result {
	if f.panic {
		panic("kaboom")
	}
	return f.res
}

func TestRunAllOverallIsWorstStatus(t *testing.T) {
	ok := fakeCheck{id: "a", res: Result{Status: OK, Message: "fine"}}
	warn := fakeCheck{id: "b", res: Result{Status: Warn, Message: "hmm", Fix: "do x"}}
	fail := fakeCheck{id: "c", res: Result{Status: Fail, Message: "broken"}}

	cases := map[string]struct {
		checks []Check
		want   Status
	}{
		"none":        {nil, OK},
		"all ok":      {[]Check{ok}, OK},
		"warn":        {[]Check{ok, warn}, Warn},
		"fail":        {[]Check{ok, fail}, Fail},
		"fail first":  {[]Check{fail, warn, ok}, Fail},
		"warn & fail": {[]Check{warn, fail}, Fail},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			rep := RunAll(context.Background(), tc.checks)
			if rep.Overall != tc.want {
				t.Fatalf("Overall = %v, want %v", rep.Overall, tc.want)
			}
			if len(rep.Checks) != len(tc.checks) {
				t.Fatalf("got %d results, want %d", len(rep.Checks), len(tc.checks))
			}
			for i, c := range tc.checks {
				if rep.Checks[i].ID != c.ID() {
					t.Fatalf("result %d is %q, want %q (order must be kept)", i, rep.Checks[i].ID, c.ID())
				}
			}
		})
	}
}

func TestRunAllRecoversFromPanic(t *testing.T) {
	rep := RunAll(context.Background(), []Check{fakeCheck{id: "p", panic: true}})
	if rep.Overall != Fail || !strings.Contains(rep.Checks[0].Message, "kaboom") || rep.Checks[0].Fix == "" {
		t.Fatalf("report = %+v", rep)
	}
}

func TestRunAllCancelledContext(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	rep := RunAll(ctx, []Check{fakeCheck{id: "a", res: Result{Status: OK}}})
	if rep.Overall != Fail {
		t.Fatalf("Overall = %v, want fail", rep.Overall)
	}
}

func TestReportCountAndJSON(t *testing.T) {
	rep := RunAll(context.Background(), []Check{
		fakeCheck{id: "a", res: Result{Status: OK, Message: "fine"}},
		fakeCheck{id: "b", res: Result{Status: Warn, Message: "hmm", Fix: "do x"}},
	})
	if rep.Count(OK) != 1 || rep.Count(Warn) != 1 || rep.Count(Fail) != 0 {
		t.Fatalf("counts wrong: %+v", rep)
	}
	b, err := json.Marshal(rep)
	if err != nil {
		t.Fatal(err)
	}
	want := `{"overall":"warn","checks":[` +
		`{"id":"a","title":"Title a","status":"ok","message":"fine"},` +
		`{"id":"b","title":"Title b","status":"warn","message":"hmm","fix":"do x"}]}`
	if string(b) != want {
		t.Fatalf("JSON =\n%s\nwant\n%s", b, want)
	}
}

func TestStatusString(t *testing.T) {
	for s, want := range map[Status]string{OK: "ok", Warn: "warn", Fail: "fail", Status(9): "Status(9)"} {
		if s.String() != want {
			t.Errorf("Status(%d).String() = %q, want %q", int(s), s.String(), want)
		}
	}
}

func TestDefaultRegistry(t *testing.T) {
	Register(fakeCheck{id: "zz-test-b", order: 1 << 30})
	Register(fakeCheck{id: "zz-test-a", order: 1 << 30})
	all := All()
	if n := len(all); n < 2 || all[n-2].ID() != "zz-test-a" || all[n-1].ID() != "zz-test-b" {
		t.Fatal("All() did not sort equal Order by ID")
	}
	defer func() {
		if recover() == nil {
			t.Fatal("duplicate Register did not panic")
		}
	}()
	Register(fakeCheck{id: "zz-test-a"})
}

func TestSkipNeverWorsensOverall(t *testing.T) {
	skip := fakeCheck{id: "s", res: Result{Status: Skip, Message: "not offered yet"}}
	ok := fakeCheck{id: "o", res: Result{Status: OK, Message: "fine"}}
	rep := RunAll(context.Background(), []Check{skip, ok})
	if rep.Overall != OK || rep.Count(Skip) != 1 {
		t.Fatalf("overall %v, skips %d", rep.Overall, rep.Count(Skip))
	}
	data, _ := json.Marshal(rep)
	if !strings.Contains(string(data), `"status":"skip"`) {
		t.Fatalf("JSON: %s", data)
	}
	if only := RunAll(context.Background(), []Check{skip}); only.Overall != OK {
		t.Fatalf("only skips: %v", only.Overall)
	}
}
