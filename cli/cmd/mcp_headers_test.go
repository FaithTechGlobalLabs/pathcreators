package cmd

import (
	"encoding/json"
	"strings"
	"testing"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
)

const testDesignGateway = "http://127.0.0.1:59999"

// designReady is a signed-in computer whose gateway is known (the local override), with
// Claude Code connecting to the design gateway.
func designReady(t *testing.T) *fakePathCreators {
	t.Helper()
	f := signedIn(t, "ok")
	dir, err := config.Dir()
	if err != nil {
		t.Fatal(err)
	}
	if _, err := steps.SetGatewayOverride(dir, testDesignGateway); err != nil {
		t.Fatal(err)
	}
	t.Setenv(serverURLEnv, testDesignGateway+"/design/mcp")
	return f
}

func TestMCPHeadersPrintsTheTokenAsJSONHeaders(t *testing.T) {
	f := designReady(t)
	code, out, errOut := run2(t, "mcp-headers")
	if code != 0 || errOut != "" {
		t.Fatalf("exit %d, stderr %q", code, errOut)
	}
	var headers map[string]string
	if err := json.Unmarshal([]byte(out), &headers); err != nil {
		t.Fatalf("not JSON: %q", out)
	}
	if len(headers) != 1 || headers["Authorization"] != "Bearer "+f.issued[0] {
		t.Fatalf("headers %v", headers)
	}
	t.Setenv(serverURLEnv, testDesignGateway+"/design/mcp/") // a trailing slash is the same server
	if code, _, _ := run2(t, "mcp-headers"); code != 0 {
		t.Fatalf("trailing slash: exit %d", code)
	}
}

func TestMCPHeadersOnlyGivesTheTokenToTheDesignGateway(t *testing.T) {
	f := designReady(t)
	for _, url := range []string{
		"https://evil.example/mcp",
		testDesignGateway + "/v1/messages",
		"http://127.0.0.1:59998/design/mcp",
		"",
	} {
		t.Setenv(serverURLEnv, url)
		code, out, errOut := run2(t, "mcp-headers")
		if code != 1 || out != "" {
			t.Errorf("%q: exit %d, stdout %q", url, code, out)
		}
		if strings.Contains(out+errOut, f.issued[0]) {
			t.Fatalf("%q: the token was printed", url)
		}
		want := "isn't PathCreators' design gateway"
		if url == "" {
			want = "only Claude Code runs this"
		}
		if !strings.Contains(errOut, want) {
			t.Errorf("%q: stderr %q", url, errOut)
		}
	}
}

func TestMCPHeadersWithoutASignIn(t *testing.T) {
	f := designReady(t)
	nowFunc = func() time.Time { return time.Date(2027, 1, 3, 0, 0, 0, 0, time.UTC) } // ended
	code, out, errOut := run2(t, "mcp-headers")
	if code != 1 || out != "" || !strings.Contains(errOut, "creator login") {
		t.Fatalf("exit %d, stdout %q, stderr %q", code, out, errOut)
	}
	if strings.Contains(errOut, f.issued[0]) {
		t.Fatal("never print the token on an error")
	}
	run2(t, "logout")
	code, out, errOut = run2(t, "mcp-headers")
	if code != 1 || out != "" || !strings.Contains(errOut, "isn't signed in") {
		t.Fatalf("after logout: exit %d, stdout %q, stderr %q", code, out, errOut)
	}
}

func TestMCPHeadersIsHidden(t *testing.T) {
	_, out, _ := run2(t, "--help")
	if strings.Contains(out, "mcp-headers") {
		t.Fatal("a plumbing command for Claude Code; not in the help list")
	}
}
