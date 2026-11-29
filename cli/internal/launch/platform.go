package launch

import "runtime"

func isWindows() bool { return runtime.GOOS == "windows" }

// ExitCode is returned by Exec on Windows, where a process can't replace itself: Creator
// runs claude, waits, and exits with its code.
type ExitCode int

func (e ExitCode) Error() string { return "claude exited" }
