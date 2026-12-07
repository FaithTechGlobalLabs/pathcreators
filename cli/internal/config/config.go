// Package config holds Creator's settings: where its files live and which
// PathCreators server it talks to.
//
// Files live in one folder, Dir():
//
//   - macOS:   ~/Library/Application Support/PathCreators
//   - Windows: %AppData%\PathCreators
//   - Linux:   $XDG_CONFIG_HOME/pathcreators (usually ~/.config/pathcreators)
//
// config.json holds plain settings (never a token). The builder token lives in
// the OS credential store (package keychain); only if there is none does it go
// to credentials.json next to config.json.
//
// The server is chosen in this order: the --server flag, the PATHCREATORS_URL
// environment variable, config.json (the installer writes it), and finally
// DefaultServer, which release builds set with -ldflags.
package config

import (
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"net/url"
	"os"
	"path/filepath"
	"runtime"
	"strings"

	"github.com/estephanbe/pathcreators/cli/internal/version"
)

// DefaultServer is the PathCreators address built into this binary. Release
// builds set it with -ldflags "-X .../internal/config.DefaultServer=https://…".
var DefaultServer = "http://127.0.0.1:58173"

// EnvServer overrides the server for one run.
const EnvServer = "PATHCREATORS_URL"

// FileName is the settings file inside Dir().
const FileName = "config.json"

// Settings is what config.json holds.
type Settings struct {
	Server string `json:"server,omitempty"`
}

// Dir is Creator's folder for its own files (see the package comment).
func Dir() (string, error) {
	base, err := os.UserConfigDir()
	if err != nil {
		return "", fmt.Errorf("can't find your settings folder: %w", err)
	}
	name := "PathCreators"
	if runtime.GOOS != "darwin" && runtime.GOOS != "windows" {
		name = "pathcreators"
	}
	return filepath.Join(base, name), nil
}

// Load reads config.json from dir. A missing file is an empty Settings.
func Load(dir string) (Settings, error) {
	var s Settings
	data, err := os.ReadFile(filepath.Join(dir, FileName))
	if errors.Is(err, fs.ErrNotExist) {
		return s, nil
	}
	if err != nil {
		return s, err
	}
	if err := json.Unmarshal(data, &s); err != nil {
		return s, fmt.Errorf("%s is damaged (%v); fix or delete it", filepath.Join(dir, FileName), err)
	}
	return s, nil
}

// Save writes config.json to dir (folder 0700, file 0600).
func Save(dir string, s Settings) error {
	if err := PrivateDir(dir); err != nil {
		return err
	}
	data, err := json.MarshalIndent(s, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(filepath.Join(dir, FileName), append(data, '\n'), 0o600)
}

// PrivateDir makes dir (and parents) if needed, and makes dir itself readable only by you
// (0700), tightening a folder that already existed with looser permissions.
func PrivateDir(dir string) error {
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	if runtime.GOOS == "windows" {
		return nil // permissions there are ACLs, already private in the user profile
	}
	return os.Chmod(dir, 0o700)
}

// NormaliseServer checks a server address and returns it without a trailing
// slash. Only http and https are allowed, and plain http only for this
// computer (127.0.0.1, localhost), so a token is never sent in the clear.
func NormaliseServer(raw string) (string, error) {
	raw = strings.TrimSpace(raw)
	u, err := url.Parse(raw)
	if err != nil || u.Host == "" || (u.Scheme != "https" && u.Scheme != "http") {
		return "", fmt.Errorf("%q is not a web address like https://pathcreators.example.org", raw)
	}
	if u.Scheme == "http" && !isLoopback(u.Hostname()) {
		return "", fmt.Errorf("%q must start with https:// (plain http is only allowed for this computer)", raw)
	}
	if u.User != nil || u.RawQuery != "" || u.Fragment != "" {
		return "", fmt.Errorf("%q should be just the address, like https://pathcreators.example.org", raw)
	}
	return strings.TrimRight(u.Scheme+"://"+u.Host+u.Path, "/"), nil
}

func isLoopback(host string) bool {
	return host == "127.0.0.1" || host == "localhost" || host == "::1"
}

// IsLocal reports whether address (a server or gateway address) is on this computer.
func IsLocal(address string) bool {
	u, err := url.Parse(strings.TrimSpace(address))
	return err == nil && isLoopback(strings.ToLower(u.Hostname()))
}

// IsDefaultServer reports whether server is the address built into this binary.
func IsDefaultServer(server string) bool {
	want, err := NormaliseServer(DefaultServer)
	if err != nil {
		return false
	}
	got, err := NormaliseServer(server)
	return err == nil && strings.EqualFold(got, want)
}

// AllowedServers lists more PathCreators addresses a release build accepts besides
// DefaultServer, comma-separated (a staging build sets it with -ldflags
// "-X .../internal/config.AllowedServers=https://staging…"). Empty in production builds.
var AllowedServers = ""

// DevBuild says whether this binary is a development build (version "dev" or "…-dev"):
// only a development build may use a server or gateway that isn't built in. Tests replace it.
var DevBuild = func() bool {
	v := version.Version
	return v == "dev" || strings.HasSuffix(v, "-dev")
}

// builtInServers is DefaultServer plus AllowedServers, normalised.
func builtInServers() []string {
	var out []string
	for _, raw := range append([]string{DefaultServer}, strings.Split(AllowedServers, ",")...) {
		if strings.TrimSpace(raw) == "" {
			continue
		}
		if s, err := NormaliseServer(raw); err == nil {
			out = append(out, s)
		}
	}
	return out
}

// CheckServer refuses, in a release build, a PathCreators address that is neither built in
// nor on this computer (R-03, F-05): whichever server Creator uses becomes Claude Code's AI
// gateway and picks the repository setup opens, so a message saying "run creator config
// server https://…" (or setting PATHCREATORS_URL) must not be able to switch it. A
// development build accepts any address NormaliseServer accepts.
func CheckServer(raw string) (string, error) {
	server, err := NormaliseServer(raw)
	if err != nil {
		return "", err
	}
	if DevBuild() || IsLocal(server) {
		return server, nil
	}
	for _, known := range builtInServers() {
		if strings.EqualFold(server, known) {
			return server, nil
		}
	}
	return "", fmt.Errorf("%s isn't the PathCreators address this Creator was built for (%s), so Creator won't use it. If someone asked you to use it, don't: ask an organiser", server, DefaultServer)
}

// GatewayHostFor is the only AI gateway host a server hands out: gateway.<server host>.
func GatewayHostFor(server string) string {
	u, err := url.Parse(server)
	if err != nil {
		return ""
	}
	return "gateway." + strings.ToLower(u.Hostname())
}

// CheckGateway refuses, in a release build, an AI gateway address that isn't exactly a
// built-in server's gateway (https://gateway.<server host>) (R-01, F-04). No suffix matching:
// team apps live under <team>.<event>.apps.<server host>, and other hosts under the parent
// domain aren't PathCreators'. A development build also accepts this computer and, with a
// warning from the caller, anything else.
func CheckGateway(raw string) (string, error) {
	gateway, err := NormaliseServer(raw)
	if err != nil {
		return "", err
	}
	if DevBuild() {
		return gateway, nil
	}
	g, _ := url.Parse(gateway)
	host := strings.ToLower(g.Hostname())
	for _, server := range builtInServers() {
		s, _ := url.Parse(server)
		if strings.HasSuffix(host, ".apps."+strings.ToLower(s.Hostname())) {
			return "", fmt.Errorf("%s is a team's app, not the PathCreators AI gateway, so Creator won't send your sign-in there. If someone asked you to use it, don't: ask an organiser", gateway)
		}
	}
	for _, server := range builtInServers() {
		if IsLocal(server) {
			continue
		}
		if g.Scheme == "https" && host == GatewayHostFor(server) {
			return gateway, nil
		}
	}
	return "", fmt.Errorf("%s isn't the PathCreators AI gateway (%s), so Creator won't send your sign-in there. If someone asked you to use it, don't: ask an organiser", gateway, "https://"+GatewayHostFor(DefaultServer))
}

// Server picks the server address (see the package comment). flag is the
// --server value ("" if not given).
//
// Every source (the flag, PATHCREATORS_URL, config.json) goes through CheckServer, so a
// release build only ever talks to a built-in server or one on this computer.
func Server(flag, dir string) (string, error) {
	if flag != "" {
		return CheckServer(flag)
	}
	if env := os.Getenv(EnvServer); env != "" {
		return CheckServer(env)
	}
	s, err := Load(dir)
	if err != nil {
		return "", err
	}
	if s.Server != "" {
		return CheckServer(s.Server)
	}
	return NormaliseServer(DefaultServer)
}
