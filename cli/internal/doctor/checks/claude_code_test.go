package checks

import (
	"context"
	"errors"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
)

func claudeCheck(found bool, version string) claudeCodeCheck {
	return claudeCodeCheck{
		lookPath: func(string) (string, error) {
			if found {
				return "/usr/local/bin/claude", nil
			}
			return "", errors.New("not found")
		},
		run: func(context.Context, string, ...string) ([]byte, error) {
			if version == "" {
				return []byte("segmentation fault"), errors.New("exit 139")
			}
			return []byte(version), nil
		},
		home: func() (string, error) { return "/nonexistent-home", nil },
		goos: "linux",
	}
}

func TestClaudeCodeCheck(t *testing.T) {
	ctx := context.Background()
	cases := []struct {
		name   string
		check  claudeCodeCheck
		status framework.Status
		says   string
	}{
		{"missing", claudeCheck(false, ""), framework.Warn, "isn't installed"},
		{"broken", claudeCheck(true, ""), framework.Fail, "didn't start"},
		{"ok", claudeCheck(true, "2.1.332 (Claude Code)"), framework.OK, "2.1.332"},
	}
	for _, tc := range cases {
		got := tc.check.Run(ctx)
		if got.Status != tc.status || !strings.Contains(got.Message, tc.says) {
			t.Errorf("%s: %+v", tc.name, got)
		}
	}
}
