package cmd

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
	"github.com/zalando/go-keyring"
)

// uninstallHome is a sandboxed home folder for in-process uninstall tests.
type uninstallHome struct {
	home, creatorDir, claudeDir, exe string
}

func newUninstallHome(t *testing.T) uninstallHome {
	t.Helper()
	if runtime.GOOS != "linux" {
		t.Skip("folder layout checked on Linux")
	}
	home := t.TempDir()
	h := uninstallHome{
		home:       home,
		creatorDir: filepath.Join(home, ".config", "pathcreators"),
		claudeDir:  filepath.Join(home, ".claude"),
		exe:        filepath.Join(home, ".local", "bin", "creator"),
	}
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", filepath.Join(home, ".config"))
	t.Setenv("XDG_CACHE_HOME", filepath.Join(home, ".cache"))
	t.Setenv("CLAUDE_CONFIG_DIR", h.claudeDir)
	t.Setenv("PATHCREATORS_URL", "http://127.0.0.1:9") // nothing listens: revocation fails, uninstall goes on
	t.Setenv("CREATOR_CREDENTIAL_STORE", "")
	writeFile(t, h.exe, "#!/bin/sh\n")
	saved, savedSteps := uninstallExecutable, setupSteps
	t.Cleanup(func() { uninstallExecutable, setupSteps = saved, savedSteps })
	uninstallExecutable = func() (string, error) { return h.exe, nil }
	setupSteps = framework.All
	return h
}

func writeFile(t *testing.T, path, text string) {
	t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(text), 0o600); err != nil {
		t.Fatal(err)
	}
}

func runIn(t *testing.T, input string, args ...string) (int, string, string) {
	t.Helper()
	root := newRootCmd()
	root.SetIn(strings.NewReader(input))
	var out, errOut bytes.Buffer
	code := run(context.Background(), root, args, &out, &errOut)
	return code, out.String(), errOut.String()
}

// Uninstall must work on a damaged setup: setup's record, Creator's settings and the
// credentials file all unreadable, and a sign-in in the keychain only uninstall's index knows.
func TestUninstallWithDamagedState(t *testing.T) {
	h := newUninstallHome(t)
	t.Setenv("PATHCREATORS_URL", "") // so the damaged config.json is read
	settings := filepath.Join(h.claudeDir, "settings.json")
	writeFile(t, settings, `{"model": "opus", "apiKeyHelper": "'/somewhere else/creator' token", "env": {"ANTHROPIC_BASE_URL": "https://gateway.pc.example", "DISABLE_TELEMETRY": "1"}}`)
	writeFile(t, filepath.Join(h.creatorDir, "setup-state.json"), "{damaged")
	writeFile(t, filepath.Join(h.creatorDir, "config.json"), "{damaged")
	writeFile(t, filepath.Join(h.creatorDir, "credentials.json"), "{damaged")
	store := keychain.New(h.creatorDir, runtime.GOOS)
	writeFile(t, filepath.Join(h.creatorDir, keychain.IndexFileName), `["http://localhost:9"]`)
	if err := keyring.Set(keychain.Service, "http://localhost:9", `{"server":"http://localhost:9","token":"pcb_old"}`); err != nil {
		t.Fatal(err)
	}

	code, out, errOut := runIn(t, "", "uninstall", "--yes")
	if code != 0 {
		t.Fatalf("exit %d\n%s\n%s", code, out, errOut)
	}
	for _, want := range []string{
		"Creator's settings can't be read", "Removed: your PathCreators sign-in for http://localhost:9",
		"Can't read what setup recorded", "Removed: apiKeyHelper (it runs creator)", "PathCreators was removed from this computer.",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("output lacks %q:\n%s", want, out)
		}
	}
	if _, _, err := store.Get("http://localhost:9"); err == nil {
		t.Error("the keychain sign-in is still there")
	}
	data, _ := os.ReadFile(settings)
	if got := compactJSON(t, data); got != `{"model":"opus","env":{"DISABLE_TELEMETRY":"1"}}` {
		t.Errorf("settings after uninstall = %s", got)
	}
	for _, gone := range []string{h.creatorDir, h.exe} {
		if _, err := os.Stat(gone); !os.IsNotExist(err) {
			t.Errorf("%s is still there", gone)
		}
	}
	// Running it again is safe.
	if code, out, errOut := runIn(t, "", "uninstall", "--yes"); code != 0 {
		t.Fatalf("second uninstall: %d\n%s\n%s", code, out, errOut)
	}
}

// A failed step keeps Creator's folder (with setup's record) and the program, so that once
// the builder fixes the problem, running uninstall again finishes the job from the record.
func TestUninstallReportsWhatItCantRemove(t *testing.T) {
	h := newUninstallHome(t)
	settings := filepath.Join(h.claudeDir, "settings.json")
	writeFile(t, settings, `{broken json`)
	writeFile(t, filepath.Join(h.creatorDir, "config.json"), `{}`)
	code, out, errOut := runIn(t, "", "uninstall", "--yes")
	if code != 1 || !strings.Contains(out, "couldn't check "+settings) || !strings.Contains(errOut, "kept, on purpose") ||
		!strings.Contains(errOut, `run "creator uninstall" again`) || !strings.Contains(errOut, "the creator program "+h.exe) {
		t.Fatalf("exit %d\n%s\n%s", code, out, errOut)
	}
	if data, _ := os.ReadFile(settings); string(data) != "{broken json" {
		t.Fatal("a broken settings file must be left as it is")
	}
	for _, kept := range []string{filepath.Join(h.creatorDir, "config.json"), h.exe} {
		if _, err := os.Stat(kept); err != nil {
			t.Fatalf("%s must be kept after a failure: %v", kept, err)
		}
	}
}

// The builder breaks settings.json with a trailing comma after setup: uninstall stops and
// keeps setup's record; once the comma is fixed, uninstall restores the builder's own value
// from that record and removes everything.
func TestUninstallTrailingCommaThenFixed(t *testing.T) {
	h := newUninstallHome(t)
	settings := filepath.Join(h.claudeDir, "settings.json")
	helper := "'" + h.exe + "' token"
	record := map[string]any{"claude-settings": map[string]any{
		"file": settings, "created_file": false, "created_env": true,
		"changes": map[string]any{
			"apiKeyHelper":           map[string]any{"had_previous": true, "previous": "my-own-helper", "removed": false, "wrote": helper},
			"env.ANTHROPIC_BASE_URL": map[string]any{"had_previous": false, "removed": false, "wrote": "https://gateway.pc.example"},
		},
	}}
	data, _ := json.Marshal(record)
	writeFile(t, filepath.Join(h.creatorDir, "setup-state.json"), string(data))
	healthy := `{"model": "opus", "apiKeyHelper": "` + strings.ReplaceAll(helper, `'`, `'`) + `", "env": {"ANTHROPIC_BASE_URL": "https://gateway.pc.example"}`
	writeFile(t, settings, healthy+`,}`)

	code, out, errOut := runIn(t, "", "uninstall", "--yes")
	if code != 1 || !strings.Contains(errOut, "kept, on purpose") {
		t.Fatalf("exit %d\n%s\n%s", code, out, errOut)
	}
	for _, kept := range []string{filepath.Join(h.creatorDir, "setup-state.json"), h.exe} {
		if _, err := os.Stat(kept); err != nil {
			t.Fatalf("%s must be kept: %v", kept, err)
		}
	}

	writeFile(t, settings, healthy+`}`) // the builder fixes the comma
	if code, out, errOut := runIn(t, "", "uninstall", "--yes"); code != 0 {
		t.Fatalf("second uninstall: %d\n%s\n%s", code, out, errOut)
	}
	got, _ := os.ReadFile(settings)
	if c := compactJSON(t, got); c != `{"model":"opus","apiKeyHelper":"my-own-helper"}` {
		t.Fatalf("settings after the fixed uninstall = %s", c)
	}
	for _, gone := range []string{h.creatorDir, h.exe} {
		if _, err := os.Stat(gone); !os.IsNotExist(err) {
			t.Fatalf("%s is still there", gone)
		}
	}
}

// A sign-in the keychain can't confirm it deleted is reported, and everything needed for a
// retry (accounts.json, the program) stays.
func TestUninstallKeychainErrorKeepsWhatARetryNeeds(t *testing.T) {
	h := newUninstallHome(t)
	server := "http://localhost:9"
	if _, err := keychain.New(h.creatorDir, runtime.GOOS).Set(server, `{"server":"http://localhost:9","token":"pcb_x"}`); err != nil {
		t.Fatal(err)
	}
	keyring.MockInitWithError(errors.New("keyring is locked"))
	t.Cleanup(keyring.MockInit)
	code, out, errOut := runIn(t, "", "uninstall", "--yes")
	if code != 1 || !strings.Contains(errOut, "may remain in your keychain") {
		t.Fatalf("exit %d\n%s\n%s", code, out, errOut)
	}
	for _, kept := range []string{filepath.Join(h.creatorDir, keychain.IndexFileName), h.exe} {
		if _, err := os.Stat(kept); err != nil {
			t.Fatalf("%s must be kept for a retry: %v", kept, err)
		}
	}
}

func TestUninstallLeavesAPackageManagersProgram(t *testing.T) {
	newUninstallHome(t)
	brew := filepath.Join(t.TempDir(), "opt", "homebrew", "bin", "creator")
	writeFile(t, brew, "#!/bin/sh\n")
	uninstallExecutable = func() (string, error) { return brew, nil }
	code, out, _ := runIn(t, "", "uninstall", "--yes")
	if code != 0 || !strings.Contains(out, "brew uninstall creator") {
		t.Fatalf("exit %d\n%s", code, out)
	}
	if _, err := os.Stat(brew); err != nil {
		t.Fatal("a Homebrew-installed creator must be left to Homebrew")
	}
	for exe, want := range map[string]string{
		"/usr/bin/creator":                      "apt remove",
		`C:\Users\maya\scoop\shims\creator.exe`: "scoop uninstall",
		"/usr/local/bin/creator":                "",
		"/home/maya/.local/bin/creator":         "",
	} {
		if got := packageManager(exe); !strings.Contains(got, want) || (want == "") != (got == "") {
			t.Errorf("packageManager(%q) = %q", exe, got)
		}
	}
}

func TestCreatorFoldersAreListedOnce(t *testing.T) {
	cache := t.TempDir()
	saved := uninstallCacheDir
	t.Cleanup(func() { uninstallCacheDir = saved })
	uninstallCacheDir = func() (string, error) { return cache, nil }
	dir := filepath.Join(t.TempDir(), "pathcreators")
	writeFile(t, filepath.Join(dir, "config.json"), "{}")
	writeFile(t, filepath.Join(cache, "pathcreators", "x"), "x")
	// A case-insensitive disk shows the same folder under both names. Where the disk is
	// case-sensitive (Linux), a link stands in for it; on macOS's default APFS the second
	// name already resolves to the same folder.
	upper := filepath.Join(cache, "PathCreators")
	if _, err := os.Stat(upper); os.IsNotExist(err) {
		if err := os.Symlink(filepath.Join(cache, "pathcreators"), upper); err != nil {
			t.Fatal(err)
		}
	} else if err != nil {
		t.Fatal(err)
	}
	if got := creatorFolders(dir); len(got) != 2 {
		t.Fatalf("creatorFolders = %v, want the settings folder and the cache folder once each", got)
	}
}

func TestUninstallAsksFirstAndDryRunChangesNothing(t *testing.T) {
	h := newUninstallHome(t)
	writeFile(t, filepath.Join(h.creatorDir, "config.json"), `{}`)
	code, out, _ := runIn(t, "n\n", "uninstall")
	if code != 0 || !strings.Contains(out, "Remove PathCreators from this computer? [y/N]") || !strings.Contains(out, "Nothing was removed.") {
		t.Fatalf("declined: %d\n%s", code, out)
	}
	if code, out, _ = runIn(t, "", "uninstall", "--dry-run"); code != 0 || !strings.Contains(out, "Dry run: nothing was removed.") {
		t.Fatalf("dry run: %d\n%s", code, out)
	}
	for _, kept := range []string{h.creatorDir, h.exe} {
		if _, err := os.Stat(kept); err != nil {
			t.Fatalf("%s was removed: %v", kept, err)
		}
	}
	devnull, _ := os.Open(os.DevNull)
	defer devnull.Close()
	root := newRootCmd()
	root.SetIn(devnull)
	var o, e bytes.Buffer
	if code := run(context.Background(), root, []string{"uninstall"}, &o, &e); code != 1 || !strings.Contains(e.String(), "creator uninstall --yes") {
		t.Fatalf("without a terminal: %d %s", code, e.String())
	}
}

func TestUninstallRemoveClaudeCode(t *testing.T) {
	h := newUninstallHome(t)
	launcher := filepath.Join(h.home, ".local", "bin", "claude")
	version := filepath.Join(h.home, ".local", "share", "claude", "versions", "2.1.332")
	writeFile(t, version, "x")
	if err := os.Symlink(version, launcher); err != nil { // the native installer's layout
		t.Fatal(err)
	}
	writeFile(t, filepath.Join(h.claudeDir, "settings.json"), `{"model": "opus"}`)
	t.Setenv("PATH", "/usr/bin:/bin")

	if code, _, _ := runIn(t, "", "uninstall", "--yes"); code != 0 {
		t.Fatal("uninstall failed")
	}
	if _, err := os.Stat(launcher); err != nil {
		t.Fatal("Claude Code must be kept without --remove-claude-code")
	}
	code, out, errOut := runIn(t, "", "uninstall", "--yes", "--remove-claude-code")
	if code != 0 || !strings.Contains(out, "Removed: Claude Code") {
		t.Fatalf("exit %d\n%s\n%s", code, out, errOut)
	}
	if _, err := os.Stat(launcher); !os.IsNotExist(err) {
		t.Fatal("Claude Code should be removed")
	}
	if _, err := os.Stat(filepath.Join(h.claudeDir, "settings.json")); err != nil {
		t.Fatal("Claude Code's own settings must stay")
	}
}

// sign-out ends the sign-in but keeps the setup.
func TestSignOutKeepsTheSetup(t *testing.T) {
	f := signedIn(t, "ok")
	claudeDir := filepath.Join(os.Getenv("HOME"), ".claude")
	t.Setenv("CLAUDE_CONFIG_DIR", claudeDir)
	settings := filepath.Join(claudeDir, "settings.json")
	writeFile(t, settings, `{"apiKeyHelper": "/home/maya/.local/bin/creator token"}`)
	code, out, _ := run2(t, "sign-out")
	if code != 0 || !strings.Contains(out, "Signed out") || !strings.Contains(out, "Your setup is kept") {
		t.Fatalf("sign-out: %d %s", code, out)
	}
	if len(f.revoked) != 1 || f.revoked[0] != f.issued[0] {
		t.Fatalf("revoked %v", f.revoked)
	}
	if code, _, _ := run2(t, "token"); code != 1 {
		t.Fatal("the token should be gone")
	}
	if data, _ := os.ReadFile(settings); !strings.Contains(string(data), "creator token") {
		t.Fatal("sign-out must keep Claude Code's settings")
	}
	if code, out, _ := run2(t, "signout"); code != 0 || !strings.Contains(out, "Nothing to do") {
		t.Fatalf("signout twice: %d %s", code, out)
	}
}

// With --yes, setup still lists its changes before making them.
func TestSetupYesStillListsTheChanges(t *testing.T) {
	a := &memStep{id: "a"}
	useSteps(t, a)
	code, out, _ := execute(t, "setup", "--yes")
	if code != 0 || !strings.Contains(out, "Setup will make these changes:") || strings.Index(out, "Would do: Step a") > strings.Index(out, "Doing: Step a") {
		t.Fatalf("code=%d\n%s", code, out)
	}
}

func TestSetupRepairMovesADamagedRecordAside(t *testing.T) {
	useSteps(t, &memStep{id: "a", done: true})
	moved := 0
	saved := recoverSetupState
	t.Cleanup(func() { recoverSetupState = saved })
	recoverSetupState = func() (string, error) { moved++; return "Setup's record was damaged; it was moved aside.", nil }
	code, out, _ := execute(t, "setup", "--repair")
	if code != 0 || moved != 1 || !strings.Contains(out, "moved aside") || !strings.Contains(out, "Repair: checking") || !strings.Contains(out, "Nothing was changed") {
		t.Fatalf("code=%d moved=%d\n%s", code, moved, out)
	}
	if code, _, errOut := execute(t, "setup", "--repair", "--undo"); code == 0 || !strings.Contains(errOut, "none of the others can be") && !strings.Contains(errOut, "[repair undo]") {
		t.Fatalf("--repair with --undo should be refused: %d %s", code, errOut)
	}
}

func TestDoctorJSONNamesTheCreatorVersion(t *testing.T) {
	useChecks(t, okCheck)
	_, out, _ := execute(t, "doctor", "--json")
	var rep map[string]any
	if err := json.Unmarshal([]byte(out), &rep); err != nil || rep["creator_version"] == "" || rep["creator_version"] == nil {
		t.Fatalf("%v\n%s", err, out)
	}
}
