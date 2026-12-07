package checks

import (
	"context"
	"net"
	"regexp"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
)

var idPattern = regexp.MustCompile(`^[a-z0-9]+(-[a-z0-9]+)*$`)

// TestRegisteredChecks validates every check that registered itself in init().
func TestRegisteredChecks(t *testing.T) {
	// The real checks read this computer: point them at empty folders and a server that
	// isn't there, so they run fast and never touch the developer's own setup.
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", home)
	t.Setenv("CLAUDE_CONFIG_DIR", home+"/.claude")
	t.Setenv("PATHCREATORS_URL", closedServer(t))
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
		if res.Status < framework.Skip || res.Status > framework.Fail {
			t.Errorf("check %q: unknown status %v", id, res.Status)
		}
		if res.Message == "" {
			t.Errorf("check %q: Message is empty", id)
		}
	}
}

// closedServer is a loopback address nothing listens on.
func closedServer(t *testing.T) string {
	t.Helper()
	l, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	addr := l.Addr().String()
	l.Close()
	return "http://" + addr
}
