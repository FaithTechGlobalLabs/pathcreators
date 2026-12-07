package launch

import (
	"archive/tar"
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/release"
)

// --- the cache: at most one request a minute (CRT-03) ---------------------------------------

type clock struct{ now time.Time }

func (c *clock) Now() time.Time { return c.now }

func TestCacheAsksAtMostOnceAMinute(t *testing.T) {
	c := &clock{now: time.Date(2026, 11, 29, 18, 0, 0, 0, time.UTC)}
	calls := 0
	cache := &Cache{Dir: t.TempDir(), Server: "https://pc.example", Now: c.Now, Fetch: func(context.Context) (*Status, error) {
		calls++
		return status(3*time.Hour, c.now), nil
	}}
	for range 20 {
		if r := cache.Get(context.Background()); r.Status == nil || !r.Fresh {
			t.Fatalf("got %+v", r)
		}
		c.now = c.now.Add(2 * time.Second)
	}
	if calls != 1 {
		t.Fatalf("%d requests in 40 s, want 1", calls)
	}
	c.now = c.now.Add(25 * time.Second) // 65 s after the first
	cache.Get(context.Background())
	if calls != 2 {
		t.Fatalf("after a minute: %d requests, want 2", calls)
	}
	// Another server's cache is never used.
	other := *cache
	other.Server = "https://other.example"
	other.Get(context.Background())
	if calls != 3 {
		t.Fatalf("a different server must be asked: %d", calls)
	}
}

func TestCacheRemembersFailuresAndKeepsTheLastGoodStatus(t *testing.T) {
	c := &clock{now: time.Date(2026, 11, 29, 18, 0, 0, 0, time.UTC)}
	fail := false
	calls := 0
	cache := &Cache{Dir: t.TempDir(), Server: "s", Now: c.Now, Fetch: func(context.Context) (*Status, error) {
		calls++
		if fail {
			return nil, &FetchError{Kind: ErrKindUnreachable, Message: "down"}
		}
		return status(3*time.Hour, c.now), nil
	}}
	cache.Get(context.Background())
	fail = true
	c.now = c.now.Add(2 * time.Minute)
	r := cache.Get(context.Background())
	if r.Status == nil || r.Fresh || r.Err == nil || r.Err.Kind != ErrKindUnreachable {
		t.Fatalf("stale status with the error expected: %+v", r)
	}
	if line := StatusLine(r, c.now); !strings.Contains(line, "as of 2 m ago") {
		t.Fatalf("old status not marked: %s", line)
	}
	c.now = c.now.Add(10 * time.Second)
	cache.Get(context.Background())
	if calls != 2 {
		t.Fatalf("a failure must be remembered for a minute too: %d requests", calls)
	}
	// Signed out: the old status is dropped (it is not this builder's any more).
	cache.Fetch = func(context.Context) (*Status, error) {
		return nil, &FetchError{Kind: ErrKindSignedOut, Message: "no"}
	}
	c.now = c.now.Add(2 * time.Minute)
	if r := cache.Get(context.Background()); r.Status != nil || r.Err.Kind != ErrKindSignedOut {
		t.Fatalf("%+v", r)
	}
}

func TestCacheLockLetsOnlyOneProcessAsk(t *testing.T) {
	dir := t.TempDir()
	c := &clock{now: time.Now()}
	calls := 0
	cache := &Cache{Dir: dir, Server: "s", Now: c.Now, Fetch: func(context.Context) (*Status, error) {
		calls++
		return status(time.Hour, c.now), nil
	}}
	if err := os.WriteFile(filepath.Join(dir, lockFile), nil, 0o600); err != nil {
		t.Fatal(err)
	}
	if r := cache.Get(context.Background()); r.Status != nil || calls != 0 {
		t.Fatalf("another process is asking: don't ask too (%d)", calls)
	}
	old := time.Now().Add(-time.Minute)
	_ = os.Chtimes(filepath.Join(dir, lockFile), old, old)
	if r := cache.Get(context.Background()); r.Status == nil || calls != 1 {
		t.Fatal("a stale lock (a process that died) must not block forever")
	}
}

// --- what the builder reads -----------------------------------------------------------------

func TestWindowAndDurations(t *testing.T) {
	now := time.Now()
	s := status(2*time.Hour+50*time.Minute+30*time.Second, now)
	if state, left, _ := s.Window(now); state != WindowOpen || Duration(left) != "2 h 50 m" {
		t.Fatalf("%s %s", state, Duration(left))
	}
	if state, _, _ := s.Window(now.Add(3 * time.Hour)); state != WindowClosed {
		t.Fatal(state)
	}
	if state, _, opens := s.Window(now.Add(-2 * time.Hour)); state != WindowNotOpen || Duration(opens) != "1 h 0 m" {
		t.Fatal(state, opens)
	}
	for d, want := range map[time.Duration]string{30 * time.Second: "under a minute", 45 * time.Minute: "45 m", 50 * time.Hour: "2 d 2 h"} {
		if got := Duration(d); got != want {
			t.Errorf("%s: %q, want %q", d, got, want)
		}
	}
	// The server's clock counts: a skewed laptop still shows the right time left.
	s.clockSkew = 10 * time.Minute
	if _, left, _ := s.Window(now); Duration(left) != "2 h 40 m" {
		t.Fatal(Duration(left))
	}
}

func TestBannerStatusLineAndCommandBlock(t *testing.T) {
	now := time.Now()
	s := status(2*time.Hour+50*time.Minute+30*time.Second, now)
	s.Deploy.State, s.Deploy.AppURL = "live", "https://lamplight.beirut.apps.example"
	banner := Banner(s, now, Style{})
	for _, want := range []string{"PathCreators · Creator", "Team Lamplight · Build Night Beirut", "2 h 50 m left · AI budget 34% used", "runs Claude Code"} {
		if !strings.Contains(banner, want) {
			t.Errorf("banner lacks %q:\n%s", want, banner)
		}
	}
	for _, line := range strings.Split(strings.TrimRight(banner, "\n"), "\n") {
		if n := len([]rune(line)); n > 80 {
			t.Errorf("banner line is %d columns (max 80): %s", n, line)
		}
	}
	if strings.Contains(Banner(s, now, Style{Color: true}), "\x1b[") == false {
		t.Error("colour expected when asked for")
	}
	line := StatusLine(Result{Status: s, Fresh: true}, now)
	if line != "PathCreators · Team Lamplight · AI budget 34% used · 2 h 50 m left · ✓ app live: https://lamplight.beirut.apps.example · runs Claude Code" {
		t.Fatalf("status line: %q", line)
	}
	block := CommandBlock(Result{Status: s, Fresh: true}, now)
	for _, want := range []string{"Team        Lamplight", "Time left   2 h 50 m tonight", "AI budget   34% used", "Live app    https://lamplight.beirut.apps.example (your latest change is live)", "Team page   https://pc.example/teams/t1"} {
		if !strings.Contains(block, want) {
			t.Errorf("block lacks %q:\n%s", want, block)
		}
	}
	for _, text := range []string{banner, line, block} {
		if strings.Contains(strings.ToLower(text), "powered by") || strings.Contains(text, "Anthropic") {
			t.Errorf("attribution must read \"runs Claude Code\" and nothing more (ADR-009): %s", text)
		}
	}
	if got := StatusLine(Result{Err: &FetchError{Kind: ErrKindNoSignIn}}, now); got != "PathCreators · not signed in: run creator login · runs Claude Code" {
		t.Fatal(got)
	}
	if !strings.Contains(CommandBlock(Result{Err: &FetchError{Message: "down"}}, now), "creator doctor") {
		t.Fatal("no next step without a status")
	}
}

func TestSessionSettingsUseOnlySupportedKeysAndFollowSkillLevel(t *testing.T) {
	now := time.Now()
	s := status(time.Hour, now)
	got := SessionSettings("/opt/path creators/creator", "https://gateway.pc.example", s)
	if got["outputStyle"] != StyleNew {
		t.Fatalf("a new builder gets %v", got["outputStyle"])
	}
	if got["apiKeyHelper"] != "'/opt/path creators/creator' token" {
		t.Fatal(got["apiKeyHelper"])
	}
	if got["statusLine"].(map[string]any)["command"] != "'/opt/path creators/creator' statusline" {
		t.Fatal(got["statusLine"])
	}
	if env := got["env"].(map[string]string); env["ANTHROPIC_BASE_URL"] != "https://gateway.pc.example" {
		t.Fatal(env)
	}
	if !strings.Contains(got["companyAnnouncements"].([]string)[0], "Welcome, Maya.") {
		t.Fatal(got["companyAnnouncements"])
	}
	// Never restrict Claude Code's sign-in methods or manage the builder's settings (ADR-009).
	for _, forbidden := range []string{"forceLoginMethod", "forceLoginOrgUUID", "allowedProviders", "permissions", "disableAllHooks"} {
		if _, ok := got[forbidden]; ok {
			t.Errorf("session settings must not set %s", forbidden)
		}
	}
	s.SkillLevel = "experienced"
	if SessionSettings("/c", "", s)["outputStyle"] != StyleExperienced {
		t.Fatal("experienced builders get the terse style")
	}
	p := &Plan{PluginDir: "/p/faithtech"}
	if args := strings.Join(ClaudeArgs(p, "/s.json", []string{"-p", "hi"}), " "); args != "--plugin-dir /p/faithtech --settings /s.json -p hi" {
		t.Fatal(args)
	}
}

// --- hooks (CRT-05) -------------------------------------------------------------------------

func hookContext(t *testing.T, out string) (string, string) {
	t.Helper()
	if out == "" {
		return "", ""
	}
	var h hookOutput
	if err := json.Unmarshal([]byte(out), &h); err != nil {
		t.Fatalf("%v: %s", err, out)
	}
	return h.Specific.Context, h.SystemMessage
}

func TestSessionStartWelcomesAndAdjustsToSkillLevel(t *testing.T) {
	now := time.Now()
	s := status(2*time.Hour, now)
	s.ProjectSummary = "A prayer wall."
	var buf bytes.Buffer
	SessionStart(&buf, HookInput{Source: "startup"}, Result{Status: s}, now)
	ctx, msg := hookContext(t, buf.String())
	for _, want := range []string{"The builder is Maya", "ask who this is for and why it matters to them", `"A prayer wall."`, "never built software before", "/team-status", "use the faithtech skill (faithtech:faithtech)"} {
		if !strings.Contains(ctx, want) {
			t.Errorf("context lacks %q: %s", want, ctx)
		}
	}
	if !strings.HasPrefix(msg, "Welcome, Maya. Team Lamplight · 2 h 0 m left tonight") {
		t.Fatal(msg)
	}
	s.SkillLevel = "experienced"
	buf.Reset()
	SessionStart(&buf, HookInput{Source: "resume"}, Result{Status: s}, now)
	ctx, msg = hookContext(t, buf.String())
	if !strings.Contains(ctx, "experienced builder") || !strings.Contains(ctx, "don't repeat a full welcome") || !strings.Contains(ctx, "faithtech skill") || msg != "" {
		t.Fatalf("resume: %q %q", ctx, msg)
	}
	buf.Reset()
	SessionStart(&buf, HookInput{}, Result{}, now)
	if ctx, _ := hookContext(t, buf.String()); !strings.Contains(ctx, "who this is for") || !strings.Contains(ctx, "faithtech skill") {
		t.Fatal("without a status, still the purpose question and the skill")
	}
}

func TestPromptRemindsOfPurposeAndTimeWithoutNagging(t *testing.T) {
	dir := t.TempDir()
	now := time.Now()
	s := status(2*time.Hour, now)
	reminders := 0
	for i := 1; i <= 16; i++ {
		var buf bytes.Buffer
		Prompt(&buf, dir, HookInput{SessionID: "a"}, Result{Status: s}, now)
		if ctx, _ := hookContext(t, buf.String()); strings.Contains(ctx, "Purpose reminder") {
			reminders++
		}
	}
	if reminders != 2 {
		t.Fatalf("%d purpose reminders in 16 prompts, want 2 (every %d)", reminders, PurposeEveryPrompts)
	}
	// 45 minutes later, a reminder even without many prompts; 25 minutes left: one time note.
	later := now.Add(PurposeEvery)
	s = status(25*time.Minute, later)
	var buf bytes.Buffer
	Prompt(&buf, dir, HookInput{SessionID: "a"}, Result{Status: s}, later)
	ctx, _ := hookContext(t, buf.String())
	if !strings.Contains(ctx, "Purpose reminder") || !strings.Contains(ctx, "25 m left tonight") {
		t.Fatalf("%q", ctx)
	}
	buf.Reset()
	Prompt(&buf, dir, HookInput{SessionID: "a"}, Result{Status: s}, later)
	if buf.Len() != 0 {
		t.Fatalf("the time note is given once: %s", buf.String())
	}
	s = status(9*time.Minute, later)
	buf.Reset()
	Prompt(&buf, dir, HookInput{SessionID: "a"}, Result{Status: s}, later)
	if ctx, _ := hookContext(t, buf.String()); !strings.Contains(ctx, "only 9 m left") {
		t.Fatalf("10-minute note: %q", ctx)
	}
}

// --- session metadata (CRT-09) --------------------------------------------------------------

func TestSessionLogHoldsOnlyMetadataAndIsCapped(t *testing.T) {
	dir := t.TempDir()
	p := &Plan{Plugin: "1.0.0", Checks: []Check{{ID: "window", Outcome: OK, Message: "secret prompt text"}}}
	for i := range maxSessionLog + 20 {
		r := StartRecord(p, "1.2.3", time.Unix(int64(i), 0))
		if err := AppendSession(dir, r); err != nil {
			t.Fatal(err)
		}
	}
	data, _ := os.ReadFile(filepath.Join(dir, SessionLogFile))
	if n := strings.Count(string(data), "\n"); n != maxSessionLog {
		t.Fatalf("%d lines, want %d", n, maxSessionLog)
	}
	if strings.Contains(string(data), "secret prompt text") {
		t.Fatal("messages are not metadata")
	}
	if got := ReadSessions(dir, 3); len(got) != 3 || got[2].At.Unix() != maxSessionLog+19 {
		t.Fatalf("%+v", got)
	}
}

// --- the plugin -----------------------------------------------------------------------------

func TestInstallPluginChecksTheSignatureAndSwapsVersions(t *testing.T) {
	ch := newChannel(t, "1.1.0", map[string][]byte{"1.0.0": bundle(t, "1.0.0"), "1.1.0": bundle(t, "1.1.0")})
	dir := t.TempDir()
	f := release.NewFetcher(ch.srv.URL, "test")
	f.Warn = io.Discard
	if err := InstallPlugin(context.Background(), f, ch.ref("1.0.0"), dir); err != nil {
		t.Fatal(err)
	}
	if v, err := InstalledPluginVersion(PluginDir(dir)); err != nil || v != "1.0.0" {
		t.Fatal(v, err)
	}
	if err := InstallPlugin(context.Background(), f, ch.ref("1.1.0"), dir); err != nil {
		t.Fatal(err)
	}
	if v, _ := InstalledPluginVersion(PluginDir(dir)); v != "1.1.0" {
		t.Fatal(v)
	}
	m, _ := os.ReadFile(filepath.Join(MarketplaceDir(dir), ".claude-plugin", "marketplace.json"))
	if !strings.Contains(string(m), `"name": "pathcreators"`) || !strings.Contains(string(m), `"source": "./faithtech"`) {
		t.Fatal(string(m))
	}
	entries, _ := os.ReadDir(MarketplaceDir(dir))
	if len(entries) != 2 {
		t.Fatalf("leftovers in the marketplace folder: %v", entries)
	}

	ch.sig = []byte("forged")
	if err := InstallPlugin(context.Background(), f, ch.ref("1.0.0"), dir); !errors.Is(err, release.ErrBadSignature) {
		t.Fatalf("forged signature: %v", err)
	}
	if v, _ := InstalledPluginVersion(PluginDir(dir)); v != "1.1.0" {
		t.Fatal("a failed install must leave the working version")
	}
	ch.sig = nil
	ch.files["faithtech-plugin_1.0.0.tar.gz"] = bundle(t, "1.0.0", entry{name: "./evil", body: "x"})
	if err := InstallPlugin(context.Background(), f, ch.ref("1.0.0"), dir); err == nil {
		t.Fatal("a bundle that doesn't match the signed checksum was installed")
	}
}

func TestUnpackRefusesUnsafeEntries(t *testing.T) {
	for name, e := range map[string]entry{
		"parent":  {name: "../escape", body: "x"},
		"abs":     {name: "/etc/x", body: "x"},
		"symlink": {name: "./link", kind: tar.TypeSymlink},
		"hard":    {name: "./hard", kind: tar.TypeLink},
	} {
		if err := unpack(bundle(t, "1.0.0", e), t.TempDir()); err == nil {
			t.Errorf("%s: unpacked", name)
		}
	}
	if err := installBundle(bundle(t, "1.0.0"), "2.0.0", t.TempDir()); err == nil {
		t.Error("a bundle of another version than signed for was installed")
	}
}

// --- the pre-flight (CRT-02) ----------------------------------------------------------------

type fakeEnv struct {
	*Env
	status   *Status
	fetchErr error
	gwErr    error
	git      map[string]string // dir -> origin
}

func newFakeEnv(t *testing.T, ch *channel, s *Status) *fakeEnv {
	t.Helper()
	home := t.TempDir()
	f := &fakeEnv{status: s, git: map[string]string{}}
	now := time.Now()
	f.Env = &Env{
		Server:     "https://pc.example",
		CreatorDir: filepath.Join(home, ".config", "pathcreators"),
		CacheDir:   filepath.Join(home, ".cache", "pathcreators"),
		Exe:        "/usr/local/bin/creator",
		Home:       home,
		Version:    "1.0.0",
		Token:      func() (string, error) { return "pcb_test", nil },
		Gateway:    func(context.Context) (string, error) { return "https://gateway.pc.example", f.gwErr },
		Probe:      func(context.Context, string) error { return nil },
		LookPath:   func(string) (string, error) { return "/usr/bin/claude", nil },
		Getwd:      func() (string, error) { return home, nil },
		Now:        func() time.Time { return now },
		Git: func(_ context.Context, dir string, args ...string) (string, error) {
			origin, ok := f.git[dir]
			if !ok {
				return "", errors.New("not a git repository")
			}
			if args[0] == "rev-parse" {
				return dir + "\n", nil
			}
			return origin + "\n", nil
		},
	}
	f.Cache = &Cache{Dir: f.CacheDir, Server: f.Server, Now: f.Now, Fetch: func(context.Context) (*Status, error) {
		if f.fetchErr != nil {
			return nil, f.fetchErr
		}
		return f.status, nil
	}}
	if ch != nil {
		f.Server = ch.srv.URL
		f.Fetcher = release.NewFetcher(ch.srv.URL, "test")
		f.Fetcher.Warn = io.Discard
		f.Cache.Server = ch.srv.URL
	}
	return f
}

func outcome(p *Plan, id string) Outcome {
	for _, c := range p.Checks {
		if c.ID == id {
			return c.Outcome
		}
	}
	return ""
}

func TestPreflightHappyPathFixesThePluginAndFindsTheRepo(t *testing.T) {
	ch := newChannel(t, "1.1.0", map[string][]byte{"1.1.0": bundle(t, "1.1.0")})
	now := time.Now()
	s := status(3*time.Hour, now)
	ref := ch.ref("1.1.0")
	s.Plugin = &ref
	s.Repository = &struct {
		Name     string `json:"name"`
		FullName string `json:"full_name"`
		URL      string `json:"url"`
	}{"lamplight", "faithtech-pc/lamplight", "https://github.com/faithtech-pc/lamplight"}
	f := newFakeEnv(t, ch, s)
	clone := filepath.Join(f.Home, "PathCreators", "lamplight")
	f.RepoFolders = func(fullName, name string) []string {
		return []string{filepath.Join(f.Home, "elsewhere"), filepath.Join(f.Home, "PathCreators", name)}
	}
	f.git[clone] = "git@github.com:FaithTech-PC/lamplight.git"

	p := Preflight(context.Background(), f.Env)
	if p.Failed() {
		t.Fatalf("%+v", p.Checks)
	}
	for id, want := range map[string]Outcome{"claude": OK, "signin": OK, "status": OK, "window": OK, "budget": OK, "gateway": OK, "plugin": Fixed, "skill": OK, "repo": OK} {
		if got := outcome(p, id); got != want {
			t.Errorf("%s: %s, want %s", id, got, want)
		}
	}
	if p.RepoDir != clone || p.PluginDir != PluginDir(f.CreatorDir) || p.Gateway != "https://gateway.pc.example" {
		t.Fatalf("%+v", p)
	}
	var out bytes.Buffer
	p.Report(&out, false)
	if !strings.Contains(out.String(), "✓ Updated the FaithTech plugin to v1.1.0 (tonight's version).") {
		t.Fatal(out.String())
	}
	// Run again: nothing to fix, no download.
	ch.hits = map[string]int{}
	if p := Preflight(context.Background(), f.Env); outcome(p, "plugin") != OK || ch.hits[PluginChannel+"/faithtech-plugin_1.1.0.tar.gz"] != 0 {
		t.Fatalf("second launch: %+v %v", p.Checks, ch.hits)
	}
}

func TestPreflightStopsWithOneNextStep(t *testing.T) {
	now := time.Now()
	cases := map[string]struct {
		setup func(f *fakeEnv)
		id    string
		next  string
		text  string
	}{
		"no claude": {func(f *fakeEnv) {
			f.LookPath = func(string) (string, error) { return "", errors.New("no") }
		}, "claude", "creator setup --install-claude-code", "isn't installed"},
		"not signed in": {func(f *fakeEnv) {
			f.Token = func() (string, error) { return "", &FetchError{Kind: ErrKindNoSignIn} }
		}, "signin", "creator login", "isn't signed in"},
		"signed out on the server": {func(f *fakeEnv) {
			f.fetchErr = &FetchError{Kind: ErrKindSignedOut, Message: "no"}
		}, "status", "creator login", "doesn't accept"},
		"offline": {func(f *fakeEnv) {
			f.fetchErr = &FetchError{Kind: ErrKindUnreachable, Message: "no"}
		}, "status", "creator doctor", "couldn't reach PathCreators"},
		"event closed": {func(f *fakeEnv) { f.status = status(-time.Minute, now) }, "window", "git push", "Tonight's event has ended"},
		"not open":     {func(f *fakeEnv) { f.status.Event.WindowOpensAt = now.Add(time.Hour) }, "window", "creator", "hasn't started yet"},
		"budget used": {func(f *fakeEnv) {
			f.status.AI.Status = "reached"
		}, "budget", "Get help on your team page", "used tonight's AI budget"},
		"no access":  {func(f *fakeEnv) { f.status.AIAccess = false }, "access", "team page", "doesn't have AI access"},
		"no gateway": {func(f *fakeEnv) { f.gwErr = errors.New("down") }, "gateway", "creator doctor", "AI gateway"},
	}
	for name, c := range cases {
		t.Run(name, func(t *testing.T) {
			f := newFakeEnv(t, nil, status(3*time.Hour, now))
			c.setup(f)
			p := Preflight(context.Background(), f.Env)
			if !p.Failed() || outcome(p, c.id) != Fail {
				t.Fatalf("%+v", p.Checks)
			}
			var out bytes.Buffer
			p.Report(&out, false)
			if !strings.Contains(out.String(), c.text) || !strings.Contains(out.String(), c.next) {
				t.Fatalf("report:\n%s", out.String())
			}
			if strings.Count(out.String(), "› ") != 1 || strings.Contains(out.String(), "! ") {
				t.Fatalf("a stopped launch shows only what stops it, with one next step:\n%s", out.String())
			}
		})
	}
}

func TestPreflightWarnsButLaunches(t *testing.T) {
	now := time.Now()
	f := newFakeEnv(t, nil, status(20*time.Minute, now))
	f.status.AI.Status, f.status.AI.Message = "near_limit", "Your team has used 85% of its AI budget."
	p := Preflight(context.Background(), f.Env)
	if p.Failed() {
		t.Fatalf("%+v", p.Checks)
	}
	for id, want := range map[string]Outcome{"window": Warn, "budget": Warn, "plugin": Warn, "repo": Warn} {
		if got := outcome(p, id); got != want {
			t.Errorf("%s: %s, want %s", id, got, want)
		}
	}
	if p.PluginDir != "" {
		t.Fatal("no plugin to load")
	}
	if !strings.Contains(p.Checks[len(p.Checks)-1].Next, "team page") {
		t.Fatalf("no repository yet: point to the team page: %+v", p.Checks[len(p.Checks)-1])
	}
}

func TestInScopeNeedsALiveStatusAnOpenWindowAndTheTeamRepo(t *testing.T) {
	now := time.Now()
	s := status(time.Hour, now)
	s.Repository = &struct {
		Name     string `json:"name"`
		FullName string `json:"full_name"`
		URL      string `json:"url"`
	}{"lamplight", "faithtech-pc/lamplight", ""}
	git := func(_ context.Context, dir string, args ...string) (string, error) {
		if !strings.HasPrefix(dir, "/w/lamplight") {
			return "", errors.New("no")
		}
		if args[0] == "rev-parse" {
			return "/w/lamplight\n", nil
		}
		return "git@github.com:faithtech-pc/lamplight.git\n", nil
	}
	in := HookInput{Cwd: "/w/lamplight/app"}
	live := Result{Status: s, Fresh: true}
	if !InScope(context.Background(), in, live, now, git) {
		t.Fatal("in scope")
	}
	cases := map[string]func() (HookInput, Result, time.Time){
		"other folder": func() (HookInput, Result, time.Time) { return HookInput{Cwd: "/w/other"}, live, now },
		"no folder":    func() (HookInput, Result, time.Time) { return HookInput{}, live, now },
		"stale status": func() (HookInput, Result, time.Time) {
			return in, Result{Status: s, Err: &FetchError{Kind: ErrKindUnreachable}}, now
		},
		"no status":     func() (HookInput, Result, time.Time) { return in, Result{}, now },
		"window closed": func() (HookInput, Result, time.Time) { return in, live, now.Add(2 * time.Hour) },
		"not open yet":  func() (HookInput, Result, time.Time) { return in, live, now.Add(-2 * time.Hour) },
	}
	for name, c := range cases {
		i, r, at := c()
		if InScope(context.Background(), i, r, at, git) {
			t.Errorf("%s: hooks must stay silent", name)
		}
	}
	noRepo := *s
	noRepo.Repository = nil
	if InScope(context.Background(), in, Result{Status: &noRepo}, now, git) {
		t.Error("no team repository: silent")
	}
}

func TestCacheIsKeyedOnTheSignIn(t *testing.T) {
	dir := t.TempDir()
	c := &clock{now: time.Now()}
	calls := map[string]int{}
	mk := func(who string) *Cache {
		return &Cache{Dir: dir, Server: "s", Who: who, Now: c.Now, Fetch: func(context.Context) (*Status, error) {
			calls[who]++
			st := status(time.Hour, c.now)
			st.Team.Name = "team of " + who
			return st, nil
		}}
	}
	if r := mk("maya").Get(context.Background()); r.Status.Team.Name != "team of maya" {
		t.Fatal(r.Status.Team.Name)
	}
	if r := mk("daniel").Get(context.Background()); r.Status.Team.Name != "team of daniel" || calls["daniel"] != 1 {
		t.Fatalf("a user switch must not see the cached status: %+v", r.Status.Team)
	}
	// Signed out (no identity): nothing cached is shown.
	nobody := &Cache{Dir: dir, Server: "s", Now: c.Now}
	if r := nobody.Get(context.Background()); r.Status != nil {
		t.Fatal("signed out, but a cached status showed")
	}
	if TokenIdentity("pcb_a") == TokenIdentity("pcb_b") || strings.Contains(TokenIdentity("pcb_a"), "pcb") {
		t.Fatal("identity")
	}
}

func TestServerMaxAgeIsCapped(t *testing.T) {
	c := &clock{now: time.Now()}
	calls := 0
	cache := &Cache{Dir: t.TempDir(), Server: "s", Now: c.Now, Fetch: func(context.Context) (*Status, error) {
		calls++
		st := status(time.Hour, c.now)
		st.MaxAge = 86400
		return st, nil
	}}
	cache.Get(context.Background())
	c.now = c.now.Add(MaxMaxAge + time.Second)
	cache.Get(context.Background())
	if calls != 2 {
		t.Fatalf("a day-long max age must be capped at %s: %d requests", MaxMaxAge, calls)
	}
}

func TestPluginsNeverGoBackUnlessTheEventPins(t *testing.T) {
	for _, c := range []struct {
		have, want string
		pinned     bool
		install    bool
	}{
		{"", "1.0.0", false, true},
		{"1.0.0", "1.0.0", false, false},
		{"1.0.0", "1.1.0", false, true},
		{"1.1.0", "1.0.0", false, false},
		{"1.1.0", "1.0.0", true, true},
		// F-18: a version that isn't a release number might be an older one.
		{"1.1.0", "abc1234", false, false},
		{"1.1.0", "abc1234", true, true},
		{"abc1234", "1.1.0", false, true},
	} {
		if got := WantsPlugin(c.have, PluginRef{Version: c.want, EventPinned: c.pinned}); got != c.install {
			t.Errorf("have %q, want %q (pinned %v): %v", c.have, c.want, c.pinned, got)
		}
	}
}

func TestPreflightNeverInstallsWithAnUntrustedKey(t *testing.T) {
	ch := newChannel(t, "1.1.0", map[string][]byte{"1.1.0": bundle(t, "1.1.0")})
	now := time.Now()
	s := status(3*time.Hour, now)
	ref := ch.ref("1.1.0")
	s.Plugin = &ref
	f := newFakeEnv(t, ch, s)
	// A release build (no built-in key) talking to a remote server.
	f.Fetcher = release.NewFetcher("https://pathcreators.example.org", "test")
	f.Fetcher.DevBuild = false
	p := Preflight(context.Background(), f.Env)
	if outcome(p, "plugin") != Warn || p.PluginDir != "" {
		t.Fatalf("%+v", p.Checks)
	}
	if !strings.Contains(fmtChecks(p), "no built-in release key") {
		t.Fatal(fmtChecks(p))
	}
	if _, err := os.Stat(PluginDir(f.CreatorDir)); !os.IsNotExist(err) {
		t.Fatal("installed with an untrusted key")
	}
	if n := ch.hits[PluginChannel+"/faithtech-plugin_1.1.0.tar.gz"]; n != 0 {
		t.Fatalf("downloaded %d times", n)
	}
}

func fmtChecks(p *Plan) string {
	var b strings.Builder
	p.Report(&b, true)
	return b.String()
}

func TestPreflightKeepsANewerPlugin(t *testing.T) {
	ch := newChannel(t, "1.1.0", map[string][]byte{"1.0.0": bundle(t, "1.0.0"), "1.1.0": bundle(t, "1.1.0")})
	now := time.Now()
	f := newFakeEnv(t, ch, status(3*time.Hour, now))
	if err := InstallPlugin(context.Background(), f.Fetcher, ch.ref("1.1.0"), f.CreatorDir); err != nil {
		t.Fatal(err)
	}
	older := ch.ref("1.0.0")
	f.status.Plugin = &older
	if p := Preflight(context.Background(), f.Env); outcome(p, "plugin") != OK || p.Plugin != "1.1.0" {
		t.Fatalf("an older, unpinned version must not replace a newer one: %+v", p.Checks)
	}
	older.EventPinned = true
	f.Cache.Forget()
	if p := Preflight(context.Background(), f.Env); outcome(p, "plugin") != Fixed || p.Plugin != "1.0.0" {
		t.Fatalf("the event pins the older version: %+v", p.Checks)
	}
}

func TestPluginIntactKnowsTheBundleAndEveryFile(t *testing.T) {
	withSkill := bundle(t, "1.1.0", entry{name: "./skills/faithtech/SKILL.md", body: "guide"})
	ch := newChannel(t, "1.1.0", map[string][]byte{"1.1.0": withSkill})
	dir := t.TempDir()
	f := release.NewFetcher(ch.srv.URL, "test")
	f.Warn = io.Discard
	ref := ch.ref("1.1.0")
	if ok, why := PluginIntact(dir, ref); ok || why == "" {
		t.Fatal("nothing installed yet")
	}
	if err := InstallPlugin(context.Background(), f, ref, dir); err != nil {
		t.Fatal(err)
	}
	if ok, why := PluginIntact(dir, ref); !ok {
		t.Fatal(why)
	}
	if entries, _ := os.ReadDir(MarketplaceDir(dir)); len(entries) != 2 {
		t.Fatalf("the receipt stays in .claude-plugin: %v", entries)
	}
	other := ref
	other.SHA256 = strings.Repeat("0", 64)
	if ok, why := PluginIntact(dir, other); ok || !strings.Contains(why, "different bundle") {
		t.Fatal(why)
	}
	skill := filepath.Join(PluginDir(dir), "skills", "faithtech", "SKILL.md")
	_ = os.WriteFile(skill, []byte("edited"), 0o600)
	if ok, why := PluginIntact(dir, ref); ok || !strings.Contains(why, "skills/faithtech/SKILL.md was changed") {
		t.Fatal(why)
	}
	_ = os.Remove(skill)
	if ok, why := PluginIntact(dir, ref); ok || !strings.Contains(why, "skills/faithtech/SKILL.md is missing") {
		t.Fatal(why)
	}
	if err := InstallPlugin(context.Background(), f, ref, dir); err != nil {
		t.Fatal(err)
	}
	_ = os.WriteFile(filepath.Join(PluginDir(dir), "extra.md"), []byte("x"), 0o600)
	if ok, why := PluginIntact(dir, ref); ok || !strings.Contains(why, "extra.md isn't part of it") {
		t.Fatal(why)
	}
	// What an older Creator left: the plugin, no receipt.
	_ = os.Remove(filepath.Join(MarketplaceDir(dir), filepath.FromSlash(receiptJS)))
	if ok, why := PluginIntact(dir, ref); ok || !strings.Contains(why, "can't be checked") {
		t.Fatal(why)
	}
}
