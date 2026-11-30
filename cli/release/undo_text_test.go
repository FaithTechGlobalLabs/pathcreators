package release

import (
	"os"
	"regexp"
	"testing"
)

// F-17: an installer's "Undo" line names "creator uninstall", which ends the sign-in on the
// server and reverses setup; "creator logout" alone leaves Claude Code pointed at PathCreators.
func TestInstallersPointUndoAtCreatorUninstall(t *testing.T) {
	undo := regexp.MustCompile(`(?m)^# Undo: (.*)$`)
	for _, name := range []string{"install.sh", "install.ps1"} {
		data, err := os.ReadFile(name)
		if err != nil {
			t.Fatal(err)
		}
		m := undo.FindSubmatch(data)
		if m == nil {
			t.Fatalf("%s has no \"# Undo:\" line", name)
		}
		if !regexp.MustCompile(`^"creator uninstall"`).Match(m[1]) {
			t.Errorf("%s: Undo should start with \"creator uninstall\", got %q", name, m[1])
		}
	}
}
