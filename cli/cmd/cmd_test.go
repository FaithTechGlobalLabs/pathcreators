package cmd

import (
	"bytes"
	"context"
	"testing"
)

// execute runs a fresh creator command tree with args and captures its output.
func execute(t *testing.T, args ...string) (code int, stdout, stderr string) {
	t.Helper()
	// Keep tests away from the real home directory and config.
	tmp := t.TempDir()
	t.Setenv("HOME", tmp)
	t.Setenv("USERPROFILE", tmp)
	t.Setenv("XDG_CONFIG_HOME", tmp)

	var out, errOut bytes.Buffer
	code = run(context.Background(), newRootCmd(), args, &out, &errOut)
	return code, out.String(), errOut.String()
}
