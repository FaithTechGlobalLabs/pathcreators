package checks

import (
	"context"
	"fmt"
	"runtime"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
)

func init() {
	framework.Register(platformCheck{goos: runtime.GOOS, goarch: runtime.GOARCH})
}

// supportedOS maps each supported GOOS to its friendly name and the minimum
// version PathCreators supports (decision D-12). Only the operating system
// family is checked here; version checks come later.
var supportedOS = map[string]struct{ name, minimum string }{
	"darwin":  {"macOS", "macOS 13 or newer"},
	"windows": {"Windows", "Windows 10 or 11"},
	"linux":   {"Linux", "Ubuntu 22.04 or newer"},
}

// platformCheck reports the computer's operating system and processor type.
type platformCheck struct {
	goos, goarch string
}

func (platformCheck) ID() string    { return "platform" }
func (platformCheck) Title() string { return "Computer type" }
func (platformCheck) Order() int    { return 10 }

func (c platformCheck) Run(context.Context) framework.Result {
	if info, ok := supportedOS[c.goos]; ok {
		return framework.Result{
			Status:  framework.OK,
			Message: fmt.Sprintf("%s on %s. PathCreators supports %s.", info.name, c.goarch, info.minimum),
		}
	}
	return framework.Result{
		Status:  framework.Warn,
		Message: fmt.Sprintf("This computer runs %q on %s, which PathCreators has not been tested on. Some things may not work.", c.goos, c.goarch),
		Fix:     "If you run into problems, use a computer with macOS 13 or newer, Windows 10 or 11, or Ubuntu 22.04 or newer.",
	}
}
