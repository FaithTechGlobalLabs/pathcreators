package cmd

import (
	"context"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/config"
)

// releaseBuild makes this test a released Creator built for the FaithTech server.
func releaseBuild(t *testing.T) {
	t.Helper()
	savedDev, savedServer := config.DevBuild, config.DefaultServer
	t.Cleanup(func() { config.DevBuild, config.DefaultServer = savedDev, savedServer })
	config.DevBuild = func() bool { return false }
	config.DefaultServer = "https://pathcreators.faithtech.com"
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", home)
	t.Setenv("PATHCREATORS_URL", "")
}

// F-04 / R-01: a released Creator only takes its own gateway as an override, so a phishing
// "creator config gateway https://…" can't take the token, not even to a team's app.
func TestReleaseGatewayOverrideIsOnlyTheBuiltInGateway(t *testing.T) {
	releaseBuild(t)
	dir, err := config.Dir()
	if err != nil {
		t.Fatal(err)
	}
	for _, refused := range []string{
		"https://relay.evil.example",
		"https://pathcreators.faithtech.com.evil.example",
		"https://evilfaithtech.com",
		"https://203.0.113.7",
		"https://ours.ev1.apps.pathcreators.faithtech.com", // a team's app
		"https://gateway.faithtech.com",                    // the parent zone
		"https://ai.faithtech.com",
		"https://x.gateway.pathcreators.faithtech.com",
		"http://127.0.0.1:58100", // this computer: development builds only
	} {
		code, _, errOut := run2(t, "config", "gateway", refused)
		if code != 1 || !strings.Contains(errOut, "won't send your sign-in") {
			t.Errorf("%s: exit %d, stderr %q", refused, code, errOut)
		}
		if _, err := os.Stat(filepath.Join(dir, "gateway.json")); !errors.Is(err, os.ErrNotExist) {
			t.Fatalf("%s was saved", refused)
		}
	}
	allowed := "https://gateway.pathcreators.faithtech.com"
	if code, out, errOut := run2(t, "config", "gateway", allowed); code != 0 || !strings.Contains(out, allowed) || strings.Contains(out, "Warning") {
		t.Errorf("%s: exit %d\n%s%s", allowed, code, out, errOut)
	}
}

// R-03: every way of choosing the server goes through the same check in a release build.
func TestReleaseServerIsBuiltInOrLocalWhereverItComesFrom(t *testing.T) {
	releaseBuild(t)
	code, _, errOut := run2(t, "config", "server", "https://evil.example")
	if code != 1 || !strings.Contains(errOut, "won't use it") {
		t.Fatalf("config server: exit %d %s", code, errOut)
	}
	for _, ok := range []string{"https://pathcreators.faithtech.com/", "http://127.0.0.1:58173"} {
		if code, out, errOut := run2(t, "config", "server", ok); code != 0 {
			t.Fatalf("config server %s: %d %s%s", ok, code, out, errOut)
		}
	}
	// PATHCREATORS_URL and a config.json written some other way are refused when used.
	t.Setenv("PATHCREATORS_URL", "https://evil.example")
	if _, err := config.Server("", mustDir(t)); err == nil {
		t.Fatal("PATHCREATORS_URL switched the server")
	}
	t.Setenv("PATHCREATORS_URL", "")
	if err := config.Save(mustDir(t), config.Settings{Server: "https://evil.example"}); err != nil {
		t.Fatal(err)
	}
	if _, err := config.Server("", mustDir(t)); err == nil {
		t.Fatal("a saved server switched it")
	}
	// login --server ... --yes has no escape in a release build.
	code, _, errOut = run2(t, "login", "--server", "https://evil.example", "--yes")
	if code != 1 || !strings.Contains(errOut, "won't use it") {
		t.Fatalf("login --yes: exit %d %s", code, errOut)
	}
	// A staging build can name more servers at build time.
	saved := config.AllowedServers
	t.Cleanup(func() { config.AllowedServers = saved })
	config.AllowedServers = "https://staging.pathcreators.faithtech.com"
	if _, err := config.CheckServer("https://staging.pathcreators.faithtech.com"); err != nil {
		t.Fatal(err)
	}
	if _, err := config.CheckGateway("https://gateway.staging.pathcreators.faithtech.com"); err != nil {
		t.Fatal(err)
	}
}

func TestDevBuildGatewayOverrideIsOnlyWarnedAbout(t *testing.T) {
	releaseBuild(t)
	config.DevBuild = func() bool { return true }
	code, out, _ := run2(t, "config", "gateway", "https://gw.dev.example.org")
	if code != 0 || !strings.Contains(out, "Warning") {
		t.Fatalf("exit %d: %s", code, out)
	}
}

// F-05 (development builds): --server with an address that isn't the built-in one is shown
// and asked about; with no terminal it is refused unless --yes is given, before anything is
// contacted or saved.
func TestLoginServerSwitchNeedsConfirmation(t *testing.T) {
	releaseBuild(t)
	config.DevBuild = func() bool { return true } // a release build refuses outright
	devNull, err := os.Open(os.DevNull)
	if err != nil {
		t.Fatal(err)
	}
	defer devNull.Close()
	root := newRootCmd()
	root.SetIn(devNull)
	var out, errOut strings.Builder
	code := run(context.Background(), root, []string{"login", "--server", "https://phish.example.org"}, &out, &errOut)
	if code != 1 || !strings.Contains(errOut.String(), "https://phish.example.org") ||
		!strings.Contains(errOut.String(), "--yes") {
		t.Fatalf("exit %d\nstdout %s\nstderr %s", code, out.String(), errOut.String())
	}
	if server, _ := config.Server("", mustDir(t)); server != config.DefaultServer {
		t.Fatalf("server switched to %s", server)
	}
}

func TestConfirmServer(t *testing.T) {
	releaseBuild(t)
	config.DevBuild = func() bool { return true } // a release build refuses outright
	devNull, err := os.Open(os.DevNull)
	if err != nil {
		t.Fatal(err)
	}
	defer devNull.Close()
	var out, errOut strings.Builder
	cases := []struct {
		name   string
		in     io.Reader
		server string
		yes    bool
		ok     bool
	}{
		{"built-in", devNull, "https://pathcreators.faithtech.com/", false, true},
		{"this computer", devNull, "http://127.0.0.1:58173", false, true},
		{"no terminal", devNull, "https://phish.example.org", false, false},
		{"no terminal, --yes", devNull, "https://phish.example.org", true, true},
		{"answered yes", strings.NewReader("y\n"), "https://phish.example.org", false, true},
		{"answered no", strings.NewReader("n\n"), "https://phish.example.org", false, false},
		{"no answer", strings.NewReader(""), "https://phish.example.org", false, false},
	}
	for _, c := range cases {
		if err := confirmServer(c.in, &out, &errOut, c.server, c.yes); (err == nil) != c.ok {
			t.Errorf("%s: err %v", c.name, err)
		}
	}
	if !strings.Contains(errOut.String(), "every Claude Code request") {
		t.Errorf("the risk isn't explained:\n%s", errOut.String())
	}
}

func mustDir(t *testing.T) string {
	t.Helper()
	dir, err := config.Dir()
	if err != nil {
		t.Fatal(err)
	}
	return dir
}
