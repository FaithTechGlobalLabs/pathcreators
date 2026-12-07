package steps

import (
	"regexp"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
)

var idPattern = regexp.MustCompile(`^[a-z0-9]+(-[a-z0-9]+)*$`)

// TestRegisteredSteps validates every step that registered itself in init().
// Duplicate IDs already panic at start-up; this catches the rest.
func TestRegisteredSteps(t *testing.T) {
	seen := map[string]bool{}
	for _, s := range framework.All() {
		id := s.ID()
		if !idPattern.MatchString(id) {
			t.Errorf("step %q: ID must be lower case words joined by dashes", id)
		}
		if seen[id] {
			t.Errorf("step %q: ID is used more than once", id)
		}
		seen[id] = true
		if s.Title() == "" {
			t.Errorf("step %q: Title is empty", id)
		}
	}
	t.Logf("%d setup step(s) registered", len(seen))
}
