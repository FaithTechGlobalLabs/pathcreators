//go:build windows

package launch

import (
	"errors"
	"os"
	"os/exec"
)

// Exec runs claude in dir with Creator's terminal and waits for it.
func Exec(claude string, args []string, dir string) error {
	cmd := exec.Command(claude, args...)
	cmd.Dir, cmd.Stdin, cmd.Stdout, cmd.Stderr = dir, os.Stdin, os.Stdout, os.Stderr
	err := cmd.Run()
	var ee *exec.ExitError
	if errors.As(err, &ee) {
		return ExitCode(ee.ExitCode())
	}
	return err
}
