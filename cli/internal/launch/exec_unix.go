//go:build !windows

package launch

import (
	"os"
	"syscall"
)

// Exec replaces Creator with claude, started in dir, so Claude Code owns the terminal and
// its exit code is the session's.
func Exec(claude string, args []string, dir string) error {
	if err := os.Chdir(dir); err != nil {
		return err
	}
	return syscall.Exec(claude, append([]string{claude}, args...), os.Environ())
}
