// Package version holds build information for the creator binary.
//
// The variables are set at build time with -ldflags, for example:
//
//	go build -ldflags "-X github.com/estephanbe/pathcreators/cli/internal/version.Version=1.2.3"
package version

import (
	"fmt"
	"runtime"
)

// Set by -ldflags -X at build time. The defaults describe a local developer build.
var (
	Version = "0.0.0-dev"
	Commit  = "none"
	Date    = "unknown"
)

// Info is a snapshot of the build information.
type Info struct {
	Version string `json:"version"`
	Commit  string `json:"commit"`
	Date    string `json:"date"`
	OS      string `json:"os"`
	Arch    string `json:"arch"`
}

// Get returns the build information for the running binary.
func Get() Info {
	return Info{
		Version: Version,
		Commit:  Commit,
		Date:    Date,
		OS:      runtime.GOOS,
		Arch:    runtime.GOARCH,
	}
}

// String formats the information on one line, for example
// "creator 0.0.0-dev (commit none, built unknown) linux/amd64".
func (i Info) String() string {
	return fmt.Sprintf("creator %s (commit %s, built %s) %s/%s", i.Version, i.Commit, i.Date, i.OS, i.Arch)
}
