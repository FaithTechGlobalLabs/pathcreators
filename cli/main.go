// Command creator is the PathCreators terminal app for builders.
//
// It sets up a builder's computer, checks that everything works, and (in a
// later story) starts Claude Code with FaithTech settings.
package main

import (
	"os"

	"github.com/estephanbe/pathcreators/cli/cmd"

	// These packages register their setup steps and doctor checks in init().
	_ "github.com/estephanbe/pathcreators/cli/internal/doctor/checks"
	_ "github.com/estephanbe/pathcreators/cli/internal/setup/steps"
)

func main() {
	os.Exit(cmd.Execute())
}
