package cmd

import (
	"context"
	"encoding/json"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
)

type stubCheck struct {
	id  string
	res framework.Result
}

func (c stubCheck) ID() string                           { return c.id }
func (c stubCheck) Title() string                        { return "Check " + c.id }
func (c stubCheck) Order() int                           { return 0 }
func (c stubCheck) Run(context.Context) framework.Result { return c.res }

func useChecks(t *testing.T, checks ...framework.Check) {
	t.Helper()
	saved := doctorChecks
	t.Cleanup(func() { doctorChecks = saved })
	doctorChecks = func() []framework.Check { return checks }
}

var (
	okCheck   = stubCheck{"a", framework.Result{Status: framework.OK, Message: "all good"}}
	warnCheck = stubCheck{"b", framework.Result{Status: framework.Warn, Message: "a bit odd", Fix: "try this"}}
	failCheck = stubCheck{"c", framework.Result{Status: framework.Fail, Message: "broken", Fix: "do that"}}
)

func TestDoctorExitCodes(t *testing.T) {
	cases := map[string]struct {
		checks   []framework.Check
		code     int
		contains []string
	}{
		"none": {nil, 0, []string{"No checks to run yet."}},
		"ok":   {[]framework.Check{okCheck}, 0, []string{"[ OK ] Check a: all good", "All checks passed."}},
		"warn": {[]framework.Check{okCheck, warnCheck}, 0, []string{"[WARN] Check b: a bit odd", "How to fix: try this", "1 warning(s)"}},
		"fail": {[]framework.Check{okCheck, warnCheck, failCheck}, 1, []string{"[FAIL] Check c: broken", "How to fix: do that", "1 check(s) failed"}},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			useChecks(t, tc.checks...)
			code, out, errOut := execute(t, "doctor")
			if code != tc.code {
				t.Fatalf("exit code = %d, want %d\n%s", code, tc.code, out)
			}
			for _, s := range tc.contains {
				if !strings.Contains(out, s) {
					t.Errorf("output missing %q:\n%s", s, out)
				}
			}
			if errOut != "" {
				t.Errorf("unexpected stderr: %q", errOut)
			}
		})
	}
}

func TestDoctorJSON(t *testing.T) {
	useChecks(t, okCheck, failCheck)
	code, out, _ := execute(t, "doctor", "--json")
	if code != 1 {
		t.Fatalf("exit code = %d, want 1", code)
	}
	var rep struct {
		Overall string `json:"overall"`
		Checks  []struct {
			ID, Status string
		} `json:"checks"`
	}
	if err := json.Unmarshal([]byte(out), &rep); err != nil {
		t.Fatalf("not JSON: %v\n%s", err, out)
	}
	if rep.Overall != "fail" || len(rep.Checks) != 2 || rep.Checks[1].Status != "fail" {
		t.Fatalf("report = %+v", rep)
	}
}
