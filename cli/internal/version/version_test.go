package version

import (
	"runtime"
	"testing"
)

func TestInfoString(t *testing.T) {
	i := Info{Version: "1.2.3", Commit: "abc123", Date: "2026-01-02", OS: "darwin", Arch: "arm64"}
	want := "creator 1.2.3 (commit abc123, built 2026-01-02) darwin/arm64"
	if got := i.String(); got != want {
		t.Fatalf("String() = %q, want %q", got, want)
	}
}

func TestGetUsesRuntime(t *testing.T) {
	i := Get()
	if i.OS != runtime.GOOS || i.Arch != runtime.GOARCH {
		t.Fatalf("Get() OS/Arch = %s/%s, want %s/%s", i.OS, i.Arch, runtime.GOOS, runtime.GOARCH)
	}
	if i.Version != Version || i.Commit != Commit || i.Date != Date {
		t.Fatalf("Get() = %+v, does not match package variables", i)
	}
}
