package checks

import (
	"context"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
)

func TestPlatformCheck(t *testing.T) {
	cases := []struct {
		goos, goarch string
		want         framework.Status
		mention      string
	}{
		{"darwin", "arm64", framework.OK, "macOS 13"},
		{"windows", "amd64", framework.OK, "Windows 10 or 11"},
		{"linux", "arm64", framework.OK, "Ubuntu 22.04"},
		{"freebsd", "amd64", framework.Warn, `"freebsd"`},
		{"plan9", "386", framework.Warn, "not been tested"},
	}
	for _, tc := range cases {
		t.Run(tc.goos+"/"+tc.goarch, func(t *testing.T) {
			res := platformCheck{goos: tc.goos, goarch: tc.goarch}.Run(context.Background())
			if res.Status != tc.want {
				t.Fatalf("status = %v, want %v (%s)", res.Status, tc.want, res.Message)
			}
			if !strings.Contains(res.Message, tc.mention) || !strings.Contains(res.Message, tc.goarch) {
				t.Fatalf("message %q should mention %q and %q", res.Message, tc.mention, tc.goarch)
			}
			if (res.Status != framework.OK) != (res.Fix != "") {
				t.Fatalf("Fix should be set exactly when the check does not pass, got %q", res.Fix)
			}
		})
	}
}
