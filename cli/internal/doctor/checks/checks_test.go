package checks

import (
	"context"
	"regexp"
	"testing"

	"github.com/faithtech/pathcreators/cli/internal/doctor/framework"
)

var idPattern = regexp.MustCompile(`^[a-z0-9]+(-[a-z0-9]+)*$`)

// TestRegisteredChecks validates every check that registered itself in init().
func TestRegisteredChecks(t *testing.T) {
	all := framework.All()
	if len(all) == 0 {
		t.Fatal("no doctor checks are registered")
	}
	seen := map[string]bool{}
	for _, c := range all {
		id := c.ID()
		if !idPattern.MatchString(id) {
			t.Errorf("check %q: ID must be lower case words joined by dashes", id)
		}
		if seen[id] {
			t.Errorf("check %q: ID is used more than once", id)
		}
		seen[id] = true
		if c.Title() == "" {
			t.Errorf("check %q: Title is empty", id)
		}
		res := c.Run(context.Background())
		if res.Status < framework.OK || res.Status > framework.Fail {
			t.Errorf("check %q: unknown status %v", id, res.Status)
		}
		if res.Message == "" {
			t.Errorf("check %q: Message is empty", id)
		}
	}
}
