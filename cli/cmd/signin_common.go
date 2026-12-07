package cmd

import (
	"errors"
	"fmt"
	"net/url"
	"os"
	"os/exec"
	"regexp"
	"runtime"
	"strings"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/signin"
	"github.com/estephanbe/pathcreators/cli/internal/version"
)

// Shared by login, whoami, token and logout. Tests replace these.
var (
	openBrowser                = startBrowser
	signinSleep signin.Sleeper = signin.Sleep
	nowFunc                    = time.Now
	newStore                   = func(dir string) *keychain.Store { return keychain.New(dir, runtime.GOOS) }
)

var osNames = map[string]string{"darwin": "macOS", "windows": "Windows", "linux": "Linux"}

// clientName is how this copy of Creator introduces itself on the approval
// page, e.g. "Creator 0.3.0 on macOS (arm64)".
func clientName() string {
	name := osNames[runtime.GOOS]
	if name == "" {
		name = runtime.GOOS
	}
	return fmt.Sprintf("Creator %s on %s (%s)", version.Get().Version, name, runtime.GOARCH)
}

func userAgent() string {
	return fmt.Sprintf("creator/%s (%s; %s)", version.Get().Version, runtime.GOOS, runtime.GOARCH)
}

// account bundles what the sign-in commands need for one server.
type account struct {
	server string
	dir    string
	vault  signin.Vault
	client *signin.Client
}

func openAccount(serverFlag string) (account, error) {
	dir, err := config.Dir()
	if err != nil {
		return account{}, err
	}
	server, err := config.Server(serverFlag, dir)
	if err != nil {
		return account{}, err
	}
	return account{
		server: server,
		dir:    dir,
		vault:  signin.Vault{Store: newStore(dir)},
		client: signin.NewClient(server, userAgent()),
	}, nil
}

var userCodeShape = regexp.MustCompile(`^[A-Z]{4}-[A-Z]{4}$`)

// checkDeviceCode refuses addresses that are not on our own server, so a
// tampered answer can't send the builder (or the browser opener) elsewhere,
// and a code that isn't the expected shape.
func checkDeviceCode(server string, dc signin.DeviceCode) error {
	want, err := url.Parse(server)
	if err != nil {
		return err
	}
	for _, raw := range []string{dc.VerificationURI, dc.VerificationURIComplete} {
		u, err := url.Parse(raw)
		if err != nil || (u.Scheme != "https" && u.Scheme != "http") || u.Host != want.Host || u.Scheme != want.Scheme {
			return errors.New("PathCreators sent a sign-in address that is not on its own site, so Creator stopped. Tell an organiser")
		}
	}
	if !userCodeShape.MatchString(dc.UserCode) {
		return errors.New("PathCreators sent a sign-in code Creator doesn't recognise. Tell an organiser")
	}
	return nil
}

// canOpenBrowser says whether starting a browser makes sense here: not over
// SSH, not on a Linux box without a display, not when CREATOR_NO_BROWSER is set.
func canOpenBrowser() bool {
	if os.Getenv("CREATOR_NO_BROWSER") != "" || os.Getenv("SSH_CONNECTION") != "" {
		return false
	}
	if runtime.GOOS == "linux" && os.Getenv("DISPLAY") == "" && os.Getenv("WAYLAND_DISPLAY") == "" {
		return false
	}
	return true
}

func startBrowser(address string) error {
	var c *exec.Cmd
	switch runtime.GOOS {
	case "darwin":
		c = exec.Command("open", address)
	case "windows":
		c = exec.Command("rundll32", "url.dll,FileProtocolHandler", address)
	default:
		c = exec.Command("xdg-open", address)
	}
	return c.Start()
}

// plain drops control characters from text the server sent before it is
// printed, so it can't move the cursor or recolour the terminal.
func plain(s string) string {
	return strings.Map(func(r rune) rune {
		if r < 0x20 || r == 0x7f || (r >= 0x80 && r < 0xa0) {
			return -1
		}
		return r
	}, s)
}

func formatTime(t time.Time) string {
	return t.Local().Format("Mon 2 Jan 2006, 15:04 MST")
}
