// Package update is "creator update" (E06.S6, CRT-06): it replaces the creator program with
// the release the PathCreators server serves, through the signed channel from E06.S1.
//
// Nothing is replaced until every check has passed:
//
//  1. GET /api/creator/release names the version the server serves (it pins it).
//  2. SHA256SUMS is checked against SHA256SUMS.sig with the trusted release key (package
//     release), and its signed "version" line must be that version, so an older, validly
//     signed release put back in the download folder is refused.
//  3. The binary for this OS and CPU must match its SHA-256 in SHA256SUMS.
//  4. The new program, written next to the old one, must run and report that version.
//
// A served version older than this one is refused unless the builder passes --allow-downgrade.
// A release build also refuses a served version that isn't a release number at all.
// Then it is renamed over the old program: one atomic rename on macOS and Linux, so a crash
// leaves the old or the new program, never half of one. Windows can't replace a running
// program, so there the old one is first renamed aside (creator.exe.old, removed on the next
// update) and the new one renamed into place, with the old one put back if that fails.
package update

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/release"
)

const maxBinary = 200 << 20

// Plan is what the server offers.
type Plan struct {
	Current   string
	Available bool
	Version   string
}

// UpToDate reports whether nothing needs to change.
func (p Plan) UpToDate() bool { return !p.Available || p.Version == p.Current }

// Downgrade reports whether the served version is older than this one.
func (p Plan) Downgrade() bool { return p.Available && release.Older(p.Version, p.Current) }

// Unversioned reports whether a release build is offered a version that isn't a release
// number (a git hash, say). Such a version can't be compared with this one, so a downgrade
// to an older signed release couldn't be told apart (F-18). Development builds take any.
func (p Plan) Unversioned() bool {
	return p.Available && !release.IsDevVersion(p.Current) && !release.Valid(p.Version)
}

// ErrNotAVersion means the server serves a Creator whose version isn't a release number.
var ErrNotAVersion = errors.New("PathCreators serves a Creator whose version isn't a release number, so Creator can't tell whether it is older than yours; nothing was changed (ask an organiser)")

// ErrDowngrade means the server serves an older Creator and the builder didn't allow it.
var ErrDowngrade = errors.New("PathCreators serves an older Creator than this one; nothing was changed (to go back anyway: creator update --allow-downgrade)")

// Updater replaces one program.
type Updater struct {
	Fetcher *release.Fetcher
	Exe     string // the program to replace (symlinks resolved)
	Current string // its version
	GOOS    string
	GOARCH  string
	// RunVersion runs a program with --version (tests replace it).
	RunVersion func(ctx context.Context, path string) (string, error)
	// AllowDowngrade lets Apply install an older version (--allow-downgrade).
	AllowDowngrade bool
}

// New returns an Updater for this program.
func New(f *release.Fetcher, current string) (*Updater, error) {
	exe, err := os.Executable()
	if err != nil {
		return nil, fmt.Errorf("can't find where creator is installed: %w", err)
	}
	if resolved, err := filepath.EvalSymlinks(exe); err == nil {
		exe = resolved
	}
	return &Updater{Fetcher: f, Exe: exe, Current: current, GOOS: runtime.GOOS, GOARCH: runtime.GOARCH, RunVersion: runVersion}, nil
}

// Check asks the server which version it serves.
func (u *Updater) Check(ctx context.Context) (Plan, error) {
	data, err := u.Fetcher.Get(ctx, "/api/creator/release", 1<<20)
	if errors.Is(err, release.ErrNotFound) {
		return Plan{Current: u.Current}, nil
	}
	if err != nil {
		return Plan{}, err
	}
	var body struct {
		Available bool   `json:"available"`
		Version   string `json:"version"`
	}
	if err := json.Unmarshal(data, &body); err != nil {
		return Plan{}, errors.New("PathCreators sent release details Creator doesn't understand")
	}
	return Plan{Current: u.Current, Available: body.Available && body.Version != "", Version: body.Version}, nil
}

// BinaryName is the release file for an OS and CPU.
func BinaryName(goos, goarch string) string {
	name := fmt.Sprintf("creator_%s_%s", goos, goarch)
	if goos == "windows" {
		name += ".exe"
	}
	return name
}

// Apply downloads, checks and installs plan.Version.
func (u *Updater) Apply(ctx context.Context, plan Plan) error {
	if plan.Unversioned() { // --allow-downgrade doesn't cover it: no release has such a version
		return ErrNotAVersion
	}
	if plan.Downgrade() && !u.AllowDowngrade {
		return ErrDowngrade
	}
	if strings.Contains(filepath.ToSlash(u.Exe), "/go-build") {
		return errors.New("this creator is a temporary build (go run); install creator, then update it")
	}
	key, err := u.Fetcher.TrustedKey(ctx)
	if err != nil {
		return err
	}
	sums, err := u.Fetcher.SignedSums(ctx, key, "/api/creator/download")
	if err != nil {
		return fmt.Errorf("couldn't check the Creator download: %w", err)
	}
	if sums.Version != plan.Version {
		return fmt.Errorf("the signed release is version %s, but PathCreators serves %s; nothing was changed (ask an organiser)", sums.Version, plan.Version)
	}
	name := BinaryName(u.GOOS, u.GOARCH)
	if _, ok := sums.Files[name]; !ok {
		return fmt.Errorf("the release has no Creator for this computer (%s/%s)", u.GOOS, u.GOARCH)
	}
	data, err := u.Fetcher.Get(ctx, "/api/creator/download/"+name, maxBinary)
	if err != nil {
		return fmt.Errorf("couldn't download Creator %s: %w", plan.Version, err)
	}
	if err := sums.Check(name, data); err != nil {
		return err
	}
	return u.install(ctx, data, plan.Version)
}

func (u *Updater) install(ctx context.Context, data []byte, version string) error {
	dir := filepath.Dir(u.Exe)
	_ = os.Remove(u.Exe + ".old") // left by an earlier update on Windows
	tmp, err := os.CreateTemp(dir, ".creator-update-*")
	if err != nil {
		return fmt.Errorf("can't write next to %s (%w); update needs to write where creator is installed", u.Exe, err)
	}
	tmpName := tmp.Name()
	defer os.Remove(tmpName) // no-op after the rename
	if _, err := tmp.Write(data); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	if err := os.Chmod(tmpName, 0o755); err != nil && u.GOOS != "windows" {
		return err
	}
	if u.GOOS == "windows" {
		renamed := tmpName + ".exe"
		if err := os.Rename(tmpName, renamed); err != nil {
			return err
		}
		tmpName = renamed
		defer os.Remove(renamed)
	}
	vctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	out, err := u.RunVersion(vctx, tmpName)
	cancel()
	if err != nil || !strings.Contains(out, "creator "+version+" ") {
		return fmt.Errorf("the downloaded Creator didn't start as version %s; nothing was changed", version)
	}
	if u.GOOS != "windows" {
		return os.Rename(tmpName, u.Exe)
	}
	old := u.Exe + ".old"
	if err := os.Rename(u.Exe, old); err != nil {
		return err
	}
	if err := os.Rename(tmpName, u.Exe); err != nil {
		_ = os.Rename(old, u.Exe)
		return err
	}
	return nil
}

func runVersion(ctx context.Context, path string) (string, error) {
	var out bytes.Buffer
	cmd := exec.CommandContext(ctx, path, "--version")
	cmd.Stdout, cmd.Stderr = &out, &out
	err := cmd.Run()
	return out.String(), err
}
