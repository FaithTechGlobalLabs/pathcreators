package cmd

import (
	"encoding/json"
	"fmt"
	"runtime"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/version"
)

func setVersion(t *testing.T, v, c, d string) {
	t.Helper()
	ov, oc, od := version.Version, version.Commit, version.Date
	t.Cleanup(func() { version.Version, version.Commit, version.Date = ov, oc, od })
	version.Version, version.Commit, version.Date = v, c, d
}

func TestVersionText(t *testing.T) {
	setVersion(t, "1.2.3", "abc1234", "2026-11-28T00:00:00Z")
	code, out, _ := execute(t, "version")
	want := fmt.Sprintf("creator 1.2.3 (commit abc1234, built 2026-11-28T00:00:00Z) %s/%s\n", runtime.GOOS, runtime.GOARCH)
	if code != 0 || out != want {
		t.Fatalf("code=%d\n got %q\nwant %q", code, out, want)
	}
}

func TestVersionDefaults(t *testing.T) {
	code, out, _ := execute(t, "version")
	want := fmt.Sprintf("creator 0.0.0-dev (commit none, built unknown) %s/%s\n", runtime.GOOS, runtime.GOARCH)
	if code != 0 || out != want {
		t.Fatalf("code=%d\n got %q\nwant %q", code, out, want)
	}
}

func TestVersionJSON(t *testing.T) {
	setVersion(t, "1.2.3", "abc1234", "2026-11-28T00:00:00Z")
	code, out, _ := execute(t, "version", "--json")
	if code != 0 {
		t.Fatalf("exit code = %d", code)
	}
	var got map[string]string
	if err := json.Unmarshal([]byte(out), &got); err != nil {
		t.Fatalf("output is not JSON: %v\n%s", err, out)
	}
	want := map[string]string{
		"version": "1.2.3", "commit": "abc1234", "date": "2026-11-28T00:00:00Z",
		"os": runtime.GOOS, "arch": runtime.GOARCH,
	}
	if len(got) != len(want) {
		t.Fatalf("JSON keys = %v, want %v", got, want)
	}
	for k, v := range want {
		if got[k] != v {
			t.Errorf("%s = %q, want %q", k, got[k], v)
		}
	}
}
