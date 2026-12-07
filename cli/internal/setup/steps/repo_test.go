package steps

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/cgi"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
)

// --- a small GitHub: private repositories over smart HTTP, with collaborators ---------------

type gitHost struct {
	t      *testing.T
	root   string // bare repositories: <root>/<owner>/<name>.git
	srv    *httptest.Server
	mu     sync.Mutex
	tokens map[string]string          // login -> password
	access map[string]map[string]bool // "owner/name" -> logins allowed
}

func newGitHost(t *testing.T) *gitHost {
	t.Helper()
	if _, err := exec.LookPath("git"); err != nil {
		t.Skip("git isn't installed")
	}
	execPath, err := exec.Command("git", "--exec-path").Output()
	if err != nil {
		t.Skip("can't find git's programs")
	}
	backend := filepath.Join(strings.TrimSpace(string(execPath)), "git-http-backend")
	if _, err := os.Stat(backend); err != nil {
		t.Skip("git http-backend isn't installed")
	}
	h := &gitHost{t: t, root: t.TempDir(), tokens: map[string]string{}, access: map[string]map[string]bool{}}
	cgiHandler := &cgi.Handler{Path: backend, Env: []string{"GIT_PROJECT_ROOT=" + h.root, "GIT_HTTP_EXPORT_ALL=1"}}
	h.srv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		parts := strings.SplitN(strings.TrimPrefix(r.URL.Path, "/"), "/", 3)
		if len(parts) < 3 {
			http.NotFound(w, r)
			return
		}
		repo := parts[0] + "/" + strings.TrimSuffix(parts[1], ".git")
		user, pass, ok := r.BasicAuth()
		h.mu.Lock()
		allowed := ok && h.tokens[user] == pass && h.access[repo][user]
		known := ok && h.tokens[user] == pass
		h.mu.Unlock()
		switch {
		case !ok || !known:
			w.Header().Set("WWW-Authenticate", `Basic realm="GitHub"`)
			http.Error(w, "Authentication required", http.StatusUnauthorized)
			return
		case !allowed:
			http.Error(w, "Repository not found.", http.StatusNotFound)
			return
		}
		cgiHandler.ServeHTTP(w, r)
	}))
	t.Cleanup(h.srv.Close)
	t.Setenv(EnvGitHubURL, h.srv.URL) // this stand-in instead of github.com
	return h
}

func (h *gitHost) bare(full string) string { return filepath.Join(h.root, full+".git") }
func (h *gitHost) url(full string) string  { return h.srv.URL + "/" + full + ".git" }

// create makes a repository with one commit on main.
func (h *gitHost) create(full string) {
	h.t.Helper()
	gitRun(h.t, "", "init", "--quiet", "--bare", "--initial-branch=main", h.bare(full))
	h.commit(full, "README.md", "# Our app\n")
}

// commit adds a commit on main, as another team member pushing.
func (h *gitHost) commit(full, file, text string) {
	h.t.Helper()
	work := filepath.Join(h.t.TempDir(), "w")
	gitRun(h.t, "", "clone", "--quiet", h.bare(full), work)
	if err := os.WriteFile(filepath.Join(work, file), []byte(text), 0o644); err != nil {
		h.t.Fatal(err)
	}
	gitRun(h.t, work, "add", file)
	gitRun(h.t, work, "-c", "user.name=Lena", "-c", "user.email=lena@example.invalid", "commit", "--quiet", "-m", "add "+file)
	gitRun(h.t, work, "push", "--quiet", "origin", "HEAD:main")
}

func (h *gitHost) allow(full, login string) {
	h.mu.Lock()
	defer h.mu.Unlock()
	if h.access[full] == nil {
		h.access[full] = map[string]bool{}
	}
	h.access[full][login] = true
}

func gitRun(t *testing.T, dir string, args ...string) string {
	t.Helper()
	c := exec.Command("git", args...)
	c.Dir = dir
	c.Env = append(os.Environ(), "GIT_TERMINAL_PROMPT=0")
	out, err := c.CombinedOutput()
	if err != nil {
		t.Fatalf("git %v: %v\n%s", args, err, out)
	}
	return strings.TrimSpace(string(out))
}

// --- the builder's computer -------------------------------------------------------------------

type laptop struct {
	home, creatorDir, bin string
	gitconfig             string
}

// newLaptop is a sandboxed home folder whose git has no credentials yet; withCredentials adds
// a credential helper (the builder's existing GitHub sign-in).
func newLaptop(t *testing.T) *laptop {
	t.Helper()
	root := t.TempDir()
	l := &laptop{home: filepath.Join(root, "home"), creatorDir: filepath.Join(root, "creator"), bin: filepath.Join(root, "bin")}
	for _, d := range []string{l.home, l.creatorDir, l.bin} {
		if err := os.MkdirAll(d, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	l.gitconfig = filepath.Join(l.home, ".gitconfig")
	if err := os.WriteFile(l.gitconfig, nil, 0o644); err != nil {
		t.Fatal(err)
	}
	// Only the programs the test needs: no GitHub CLI, Credential Manager or SSH unless a
	// test adds a stand-in.
	tools := filepath.Join(root, "tools")
	if err := os.MkdirAll(tools, 0o755); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"git", "sh", "cat", "touch"} {
		if p, err := exec.LookPath(name); err == nil {
			if err := os.Symlink(p, filepath.Join(tools, name)); err != nil {
				t.Fatal(err)
			}
		}
	}
	t.Setenv("HOME", l.home)
	t.Setenv("GIT_CONFIG_GLOBAL", l.gitconfig)
	t.Setenv("GIT_CONFIG_NOSYSTEM", "1")
	t.Setenv("PATH", l.bin+string(os.PathListSeparator)+tools)
	return l
}

func (l *laptop) withCredentials(t *testing.T, login, token string) {
	t.Helper()
	helper := filepath.Join(l.home, "git-credential-test")
	script := "#!/bin/sh\ntest \"$1\" = get || exit 0\ncat >/dev/null\nprintf 'username=%s\\npassword=%s\\n' '" + login + "' '" + token + "'\n"
	if err := os.WriteFile(helper, []byte(script), 0o755); err != nil {
		t.Fatal(err)
	}
	gitRun(t, "", "config", "--file", l.gitconfig, "credential.helper", helper)
}

func (l *laptop) script(t *testing.T, name, body string) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(l.bin, name), []byte("#!/bin/sh\n"+body), 0o755); err != nil {
		t.Fatal(err)
	}
}

// --- PathCreators -------------------------------------------------------------------------------

type repoServer struct {
	mu      sync.Mutex
	srv     *httptest.Server
	answer  TeamRepo
	status  int
	resends int
}

func newRepoServer(t *testing.T) *repoServer {
	t.Helper()
	s := &repoServer{status: http.StatusOK}
	mux := http.NewServeMux()
	reply := func(w http.ResponseWriter, r *http.Request) {
		s.mu.Lock()
		defer s.mu.Unlock()
		if r.Header.Get("Authorization") != "Bearer pcb_test" {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		if s.status != http.StatusOK {
			w.WriteHeader(s.status)
			return
		}
		if r.Method == http.MethodPost {
			s.resends++
		}
		w.Header().Set("Content-Type", "application/json")
		_ = json.NewEncoder(w).Encode(s.answer)
	}
	mux.HandleFunc("GET /api/creator/repository", reply)
	mux.HandleFunc("POST /api/creator/repository/resend", reply)
	s.srv = httptest.NewServer(mux)
	t.Cleanup(s.srv.Close)
	return s
}

func (s *repoServer) set(f func(*TeamRepo)) {
	s.mu.Lock()
	defer s.mu.Unlock()
	f(&s.answer)
}

func readyRepo(host *gitHost, full, status string) TeamRepo {
	name := full[strings.Index(full, "/")+1:]
	return TeamRepo{
		TeamID: "t1",
		Stage:  "ready",
		Repository: &RepoLinks{
			Name: name, FullName: full,
			URL:           host.srv.URL + "/" + full,
			CloneURL:      host.url(full),
			InvitationURL: host.srv.URL + "/" + full + "/invitations",
		},
		Invite: RepoInvite{Status: status, GitHubLogin: "daniel-pcdemo-x9", CanResend: true, ResendsPerDay: 3},
	}
}

func repoStepFor(l *laptop, server string) *teamRepoStep {
	tools := realRepoTools()
	tools.terminal = func() bool { return false }
	return &teamRepoStep{env: func() (repoEnv, error) {
		return repoEnv{home: l.home, creatorDir: l.creatorDir, server: server, token: "pcb_test", tools: tools}, nil
	}}
}

func skipOnWindows(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("the test's git helpers are shell scripts")
	}
}

// --- tests --------------------------------------------------------------------------------------

// The story demo at the step level: a pending invitation stops setup with the link; once
// accepted, setup clones; a re-run changes nothing; a teammate's push is fast-forwarded; the
// builder's own work is never touched; undo forgets the clone and keeps it.
func TestRepoStepInviteCloneUpdateAndUndo(t *testing.T) {
	skipOnWindows(t)
	ctx := context.Background()
	host := newGitHost(t)
	full := "faithtech-builds/bn1-lamplight-a1b2c3"
	host.create(full)
	host.tokens["daniel-pcdemo-x9"] = "gh-token-daniel"
	l := newLaptop(t)
	l.withCredentials(t, "daniel-pcdemo-x9", "gh-token-daniel")
	api := newRepoServer(t)
	api.set(func(r *TeamRepo) { *r = readyRepo(host, full, "pending") })
	s := repoStepFor(l, api.srv.URL)
	notes := captureNotes(t)

	// 1. Invitation pending: told exactly what to do, nothing downloaded.
	if done, err := s.Check(ctx); done || err != nil {
		t.Fatalf("pending invite: done=%v err=%v", done, err)
	}
	lines, _ := s.Preview(ctx)
	preview := strings.Join(lines, "\n")
	for _, want := range []string{"Accept your invitation to " + full, full + "/invitations", "signed in to GitHub as daniel-pcdemo-x9", "creator repo resend-invite", "run creator setup again"} {
		if !strings.Contains(preview, want) {
			t.Errorf("preview lacks %q:\n%s", want, preview)
		}
	}
	_, err := framework.Run(ctx, []framework.Step{s}, framework.Options{})
	if err == nil || !strings.Contains(err.Error(), "Accept your invitation") {
		t.Fatalf("setup should stop and say to accept: %v", err)
	}
	folder := DefaultRepoFolder(l.home, "bn1-lamplight-a1b2c3")
	if exists(folder) {
		t.Fatal("nothing should be downloaded before the invitation is accepted")
	}

	// 2. Accepted on GitHub: the re-run clones into ~/PathCreators/<name>.
	host.allow(full, "daniel-pcdemo-x9")
	api.set(func(r *TeamRepo) { r.Invite.Status = "accepted" })
	lines, _ = s.Preview(ctx)
	if got := strings.Join(lines, "\n"); !strings.Contains(got, "into "+folder) || !strings.Contains(got, "sign-in already on this computer") || !strings.Contains(got, "creator repo folder") {
		t.Errorf("clone preview: %s", got)
	}
	sum, err := framework.Run(ctx, []framework.Step{s}, framework.Options{})
	if err != nil || len(sum.Changed) != 1 {
		t.Fatalf("clone: %+v %v", sum, err)
	}
	if got := gitRun(t, folder, "config", "--get", "remote.origin.url"); got != host.url(full) {
		t.Fatalf("origin = %s", got)
	}
	if !exists(filepath.Join(folder, "README.md")) {
		t.Fatal("the clone has no files")
	}
	if strings.Contains(gitRun(t, folder, "config", "--list", "--local"), "gh-token") {
		t.Fatal("a GitHub credential was written into the clone")
	}
	if !strings.Contains(notes.String(), "Your team's code is in "+folder) {
		t.Errorf("notes: %s", notes.String())
	}

	// 3. A re-run on a healthy clone changes nothing.
	if sum, err := framework.Run(ctx, []framework.Step{s}, framework.Options{}); err != nil || len(sum.Changed) != 0 {
		t.Fatalf("re-run: %+v %v", sum, err)
	}

	// 4. A teammate pushed: a clean clone is fast-forwarded.
	host.commit(full, "PLAN.md", "# Plan\n")
	if done, _ := s.Check(ctx); done {
		t.Fatal("a clone behind GitHub should be brought up to date")
	}
	if _, err := framework.Run(ctx, []framework.Step{s}, framework.Options{}); err != nil {
		t.Fatal(err)
	}
	if !exists(filepath.Join(folder, "PLAN.md")) {
		t.Fatal("not fast-forwarded")
	}

	// 5. The builder has local work: setup leaves it alone, even when GitHub moved on.
	if err := os.WriteFile(filepath.Join(folder, "README.md"), []byte("my edit\n"), 0o644); err != nil {
		t.Fatal(err)
	}
	host.commit(full, "MORE.md", "more\n")
	if done, err := s.Check(ctx); !done || err != nil {
		t.Fatalf("a clone with local changes is left alone: %v %v", done, err)
	}
	if data, _ := os.ReadFile(filepath.Join(folder, "README.md")); string(data) != "my edit\n" {
		t.Fatal("the builder's change was touched")
	}

	// 6. Undo forgets the clone and keeps every file.
	undoAll(t, s)
	if found, _ := s.HasRecord(ctx); found {
		t.Fatal("undo should forget the clone")
	}
	if data, _ := os.ReadFile(filepath.Join(folder, "README.md")); string(data) != "my edit\n" {
		t.Fatal("undo must never delete or change the clone")
	}
	if !strings.Contains(notes.String(), "stays in "+folder) {
		t.Errorf("undo notes: %s", notes.String())
	}
	// Uninstall's Remover takes nothing away either.
	if lines, err := s.Remove(ctx, framework.RemoveOptions{}); len(lines) != 0 || err != nil || !exists(folder) {
		t.Fatalf("remove: %v %v", lines, err)
	}
	// Run again: the clone is found and remembered, nothing is downloaded or changed.
	lines, _ = s.Preview(ctx)
	if got := strings.Join(lines, "\n"); !strings.Contains(got, "found your team's repository already at "+folder) {
		t.Errorf("adopt preview: %s", got)
	}
	if _, err := framework.Run(ctx, []framework.Step{s}, framework.Options{}); err != nil {
		t.Fatal(err)
	}
	var rec repoRecord
	if found, _ := loadRecord(l.creatorDir, repoStepID, &rec); !found || rec.ClonedBySetup || rec.Path != folder {
		t.Fatalf("record after adopting: %+v", rec)
	}
}

func TestRepoStepNeverClobbersAFolder(t *testing.T) {
	skipOnWindows(t)
	ctx := context.Background()
	host := newGitHost(t)
	full := "faithtech-builds/team-x"
	host.create(full)
	host.tokens["daniel-pcdemo-x9"] = "tok"
	host.allow(full, "daniel-pcdemo-x9")
	l := newLaptop(t)
	l.withCredentials(t, "daniel-pcdemo-x9", "tok")
	api := newRepoServer(t)
	api.set(func(r *TeamRepo) { *r = readyRepo(host, full, "accepted") })
	s := repoStepFor(l, api.srv.URL)

	// Something else is in the default folder.
	folder := DefaultRepoFolder(l.home, "team-x")
	if err := os.MkdirAll(folder, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(folder, "notes.txt"), []byte("mine"), 0o644); err != nil {
		t.Fatal(err)
	}
	_, err := framework.Run(ctx, []framework.Step{s}, framework.Options{})
	if err == nil || !strings.Contains(err.Error(), "has other files in it") || !strings.Contains(err.Error(), "creator repo folder") {
		t.Fatalf("a folder with other files: %v", err)
	}

	// Another repository: refused, named.
	other := filepath.Join(l.home, "elsewhere")
	gitRun(t, "", "init", "--quiet", other)
	gitRun(t, other, "remote", "add", "origin", "https://github.com/someone-pcdemo-x9/else.git")
	if _, err := setFolderOverride(l.creatorDir, other); err != nil {
		t.Fatal(err)
	}
	_, err = framework.Run(ctx, []framework.Step{s}, framework.Options{})
	if err == nil || !strings.Contains(err.Error(), "different git repository (https://github.com/someone-pcdemo-x9/else.git)") {
		t.Fatalf("another repository: %v", err)
	}

	// A folder the builder chose: the clone goes there.
	chosen := filepath.Join(l.home, "code", "our-app")
	if _, err := setFolderOverride(l.creatorDir, chosen); err != nil {
		t.Fatal(err)
	}
	if _, err := framework.Run(ctx, []framework.Step{s}, framework.Options{}); err != nil {
		t.Fatal(err)
	}
	if got := gitRun(t, chosen, "config", "--get", "remote.origin.url"); got != host.url(full) {
		t.Fatalf("origin = %s", got)
	}
	if data, _ := os.ReadFile(filepath.Join(folder, "notes.txt")); string(data) != "mine" {
		t.Fatal("the other folder was touched")
	}
}

func TestRepoStepWaitsWhileThereIsNothingToGet(t *testing.T) {
	ctx := context.Background()
	l := newLaptop(t)
	api := newRepoServer(t)
	api.set(func(r *TeamRepo) { *r = TeamRepo{Stage: "can_create", Invite: RepoInvite{Status: "not_invited"}} })
	s := repoStepFor(l, api.srv.URL)
	if done, err := s.Check(ctx); !done || err != nil {
		t.Fatalf("no repository yet: done=%v %v", done, err)
	}
	if title := s.Title(); !strings.Contains(title, "nothing to get yet") || !strings.Contains(title, "team leader") || !strings.Contains(title, "Create repository") {
		t.Errorf("title: %s", title)
	}
	// A server without the feature: skipped, said so.
	api.mu.Lock()
	api.status = http.StatusNotFound
	api.mu.Unlock()
	if done, err := s.Check(ctx); !done || err != nil || !strings.Contains(s.Title(), "doesn't offer") {
		t.Fatalf("no feature: %v %v %s", done, err, s.Title())
	}
	// Not signed in yet: the sign-in step comes first.
	api.mu.Lock()
	api.status = http.StatusOK
	api.mu.Unlock()
	signedOut := &teamRepoStep{env: func() (repoEnv, error) {
		return repoEnv{home: l.home, creatorDir: l.creatorDir, server: api.srv.URL, tools: realRepoTools()}, nil
	}}
	if done, _ := signedOut.Check(ctx); done {
		t.Fatal("before sign-in the step can't be done")
	}
	if lines, _ := signedOut.Preview(ctx); !strings.Contains(strings.Join(lines, " "), "once this computer is signed in") {
		t.Errorf("signed-out preview: %v", lines)
	}
	// No GitHub username in the intake: the builder is told where to add it.
	api.set(func(r *TeamRepo) {
		*r = TeamRepo{Stage: "ready", Repository: &RepoLinks{Name: "x", FullName: "o/x", CloneURL: "https://github.com/o/x.git"}, Invite: RepoInvite{Status: "no_username"}}
	})
	if err := s.Apply(ctx); err == nil || !strings.Contains(err.Error(), "GitHub username") {
		t.Fatalf("no username: %v", err)
	}
}

func TestGitSignInIsFoundOrGuided(t *testing.T) {
	skipOnWindows(t)
	ctx := context.Background()
	host := newGitHost(t)
	full := "faithtech-builds/team-y"
	host.create(full)
	host.tokens["daniel-pcdemo-x9"] = "gh-cli-token"
	host.allow(full, "daniel-pcdemo-x9")
	l := newLaptop(t)
	tools := realRepoTools()
	tools.terminal = func() bool { return false }

	// Nothing to sign in with: what to install.
	p := findAuth(ctx, tools, host.url(full))
	if p.kind != authNone {
		t.Fatalf("no credentials: %v", p.kind)
	}
	_, err := signIn(ctx, tools, p, "daniel-pcdemo-x9")
	for _, want := range []string{"https://cli.github.com", "Git Credential Manager", "SSH key", "the GitHub account daniel-pcdemo-x9", "never asks for or keeps your GitHub password"} {
		if err == nil || !strings.Contains(err.Error(), want) {
			t.Errorf("no-auth help lacks %q: %v", want, err)
		}
	}

	// Git Credential Manager installed: it signs in with the browser during the clone.
	l.script(t, "git-credential-manager", "test \"$1\" = --version && echo 2.6.0 && exit 0\nexit 1\n")
	if p := findAuth(ctx, tools, host.url(full)); p.kind != authGCM || p.helper != "manager" {
		t.Fatalf("gcm: %+v", p)
	}
	if _, err := signIn(ctx, tools, findAuth(ctx, tools, host.url(full)), ""); err == nil || !strings.Contains(err.Error(), "in a terminal") {
		t.Fatalf("gcm without a terminal: %v", err)
	}

	// The GitHub CLI, not signed in: its browser sign-in, or the command when there's no terminal.
	state := filepath.Join(l.home, "gh-signed-in")
	l.script(t, "gh", `case "$1 $2" in
"auth status") test -f '`+state+`' ;;
"auth login") touch '`+state+`' ;;
"auth git-credential") test "$3" = get || exit 0; cat >/dev/null; test -f '`+state+`' || exit 1; printf 'username=daniel-pcdemo-x9\npassword=gh-cli-token\n' ;;
*) exit 2 ;;
esac
`)
	p = findAuth(ctx, tools, host.url(full))
	if p.kind != authGHLogin {
		t.Fatalf("gh signed out: %v", p.kind)
	}
	if _, err := signIn(ctx, tools, p, "daniel-pcdemo-x9"); err == nil || !strings.Contains(err.Error(), "gh auth login --hostname 127.0.0.1") {
		t.Fatalf("gh login without a terminal: %v", err)
	}
	var ran []string
	tools.terminal = func() bool { return true }
	tools.interactive = func(ctx context.Context, dir, name string, args ...string) error {
		ran = append(ran, filepath.Base(name)+" "+strings.Join(args, " "))
		_, err := runQuiet(ctx, dir, name, args...)
		return err
	}
	got, err := signIn(ctx, tools, p, "daniel-pcdemo-x9")
	if err != nil || got.kind != authGH || len(ran) != 1 || !strings.HasPrefix(ran[0], "gh auth login --hostname 127.0.0.1") || !strings.Contains(ran[0], "--web") {
		t.Fatalf("gh browser sign-in: %+v %v %v", got, err, ran)
	}

	// Signed in to the GitHub CLI: setup clones with it and saves it in the clone only.
	api := newRepoServer(t)
	api.set(func(r *TeamRepo) { *r = readyRepo(host, full, "accepted") })
	s := repoStepFor(l, api.srv.URL)
	s.env = func() (repoEnv, error) {
		return repoEnv{home: l.home, creatorDir: l.creatorDir, server: api.srv.URL, token: "pcb_test", tools: tools}, nil
	}
	lines, _ := s.Preview(ctx)
	if joined := strings.Join(lines, "\n"); !strings.Contains(joined, "through the GitHub CLI") {
		t.Fatalf("gh preview: %s", joined)
	}
	if _, err := framework.Run(ctx, []framework.Step{s}, framework.Options{}); err != nil {
		t.Fatal(err)
	}
	folder := DefaultRepoFolder(l.home, "team-y")
	helpers := gitRun(t, folder, "config", "--local", "--get-all", "credential.helper")
	if !strings.HasSuffix(helpers, "gh' auth git-credential") && !strings.HasSuffix(helpers, "gh auth git-credential") {
		t.Fatalf("clone's helpers: %q", helpers)
	}
	if global, _ := os.ReadFile(l.gitconfig); len(global) != 0 {
		t.Fatalf("the builder's global git settings changed: %s", global)
	}
	// Later the GitHub CLI signs out: setup notices git can't reach it, and says how to fix it.
	if err := os.Remove(state); err != nil {
		t.Fatal(err)
	}
	tools.terminal = func() bool { return false }
	if done, _ := s.Check(ctx); done {
		t.Fatal("a clone git can't reach isn't done")
	}
	if err := s.Apply(ctx); err == nil || !strings.Contains(err.Error(), "gh auth login") {
		t.Fatalf("repair without a terminal: %v", err)
	}
}

func TestRepoKey(t *testing.T) {
	same := []string{
		"https://github.com/FaithTech-Builds/Team-X.git",
		"https://github.com/faithtech-builds/team-x",
		"https://daniel:secret@github.com/faithtech-builds/team-x/",
		"git@github.com:faithtech-builds/team-x.git",
		"ssh://git@github.com/faithtech-builds/team-x.git",
	}
	for _, s := range same {
		if !sameRepo(s, same[0]) {
			t.Errorf("%s should be the same repository as %s (%s vs %s)", s, same[0], repoKey(s), repoKey(same[0]))
		}
	}
	for _, s := range []string{"https://github.com/faithtech-builds/team-y.git", "https://gitlab.com/faithtech-builds/team-x.git", ""} {
		if sameRepo(s, same[0]) {
			t.Errorf("%s isn't %s", s, same[0])
		}
	}
	if got, ok := sshAddress("https://github.com/o/r.git"); !ok || got != "git@github.com:o/r.git" {
		t.Errorf("ssh address: %s %v", got, ok)
	}
	if _, ok := sshAddress("http://127.0.0.1:9/o/r.git"); ok {
		t.Error("SSH is only tried for github.com")
	}
	if got := redact("https://daniel:secret@github.com/o/r.git"); strings.Contains(got, "secret") {
		t.Errorf("redact: %s", got)
	}
}

func TestRepoFolderSetting(t *testing.T) {
	l := newLaptop(t)
	got, err := setFolderOverride(l.creatorDir, "~/code/app")
	if err != nil || got != filepath.Join(l.home, "code", "app") {
		t.Fatalf("set: %s %v", got, err)
	}
	if read, _ := folderOverride(l.creatorDir); read != got {
		t.Fatalf("read back: %s", read)
	}
	if _, err := setFolderOverride(l.creatorDir, ""); err != nil {
		t.Fatal(err)
	}
	if read, _ := folderOverride(l.creatorDir); read != "" {
		t.Fatalf("cleared: %s", read)
	}
}

func TestInspectTeamRepoForDoctor(t *testing.T) {
	skipOnWindows(t)
	ctx := context.Background()
	host := newGitHost(t)
	full := "faithtech-builds/team-z"
	host.create(full)
	host.tokens["daniel-pcdemo-x9"] = "tok"
	l := newLaptop(t)
	l.withCredentials(t, "daniel-pcdemo-x9", "tok")
	api := newRepoServer(t)
	api.set(func(r *TeamRepo) { *r = readyRepo(host, full, "pending") })
	e := repoEnv{home: l.home, creatorDir: l.creatorDir, server: api.srv.URL, token: "pcb_test", tools: realRepoTools()}

	r := inspectRepo(ctx, e)
	if r.Err != nil || r.Access == nil || r.Cloned || r.Where != "default" {
		t.Fatalf("pending: %+v", r)
	}
	host.allow(full, "daniel-pcdemo-x9")
	r = inspectRepo(ctx, e)
	if r.Access != nil || r.DefaultBranch != "main" || r.OriginMatches {
		t.Fatalf("accepted, not cloned: %+v", r)
	}
	gitRun(t, "", "-c", "credential.helper=", "clone", "--quiet", host.bare(full), r.Folder)
	gitRun(t, r.Folder, "remote", "set-url", "origin", host.url(full))
	r = inspectRepo(ctx, e)
	if !r.OriginMatches || !r.BranchPresent || r.Access != nil {
		t.Fatalf("cloned: %+v", r)
	}
	if (inspectRepo(ctx, repoEnv{server: api.srv.URL})).NotSignedIn() != true {
		t.Fatal("no token: not signed in")
	}
}

// A hostile or broken server can't choose what git runs: anything but
// https://github.com/<owner>/<name>.git with safe names is refused before git is started.
func TestHostileRepositoryAddressesNeverReachGit(t *testing.T) {
	ctx := context.Background()
	l := newLaptop(t)
	t.Setenv(EnvGitHubURL, "")
	api := newRepoServer(t)
	var ran []string
	tools := repoTools{
		lookPath: func(string) (string, error) { return "", os.ErrNotExist },
		run: func(_ context.Context, _, name string, args ...string) (string, error) {
			ran = append(ran, name+" "+strings.Join(args, " "))
			return "", nil
		},
		interactive: func(_ context.Context, _, name string, args ...string) error {
			ran = append(ran, name+" "+strings.Join(args, " "))
			return nil
		},
		terminal: func() bool { return true },
	}
	s := &teamRepoStep{env: func() (repoEnv, error) {
		return repoEnv{home: l.home, creatorDir: l.creatorDir, server: api.srv.URL, token: "pcb_test", tools: tools}, nil
	}}
	good := func() RepoLinks {
		return RepoLinks{Name: "team-x", FullName: "faithtech-builds/team-x", CloneURL: "https://github.com/faithtech-builds/team-x.git"}
	}
	cases := map[string]func(*RepoLinks){
		"option as address": func(l *RepoLinks) { l.CloneURL = "--upload-pack=touch /tmp/pwned" },
		"option after host": func(l *RepoLinks) { l.CloneURL = "https://github.com/faithtech-builds/team-x.git --upload-pack=x" },
		"foreign host":      func(l *RepoLinks) { l.CloneURL = "https://evil.example/faithtech-builds/team-x.git" },
		"github lookalike":  func(l *RepoLinks) { l.CloneURL = "https://github.com.evil.example/faithtech-builds/team-x.git" },
		"file":              func(l *RepoLinks) { l.CloneURL = "file:///etc/team-x.git" },
		"ext transport":     func(l *RepoLinks) { l.CloneURL = "ext::sh -c touch% /tmp/pwned" },
		"plain http":        func(l *RepoLinks) { l.CloneURL = "http://github.com/faithtech-builds/team-x.git" },
		"user in address":   func(l *RepoLinks) { l.CloneURL = "https://x:y@github.com/faithtech-builds/team-x.git" },
		"other repository":  func(l *RepoLinks) { l.CloneURL = "https://github.com/faithtech-builds/other.git" },
		"name mismatch":     func(l *RepoLinks) { l.Name = "other" },
		"dot-dot name": func(l *RepoLinks) {
			l.Name, l.FullName, l.CloneURL = "..", "faithtech-builds/..", "https://github.com/faithtech-builds/...git"
		},
		"dot owner":           func(l *RepoLinks) { l.FullName, l.CloneURL = "./team-x", "https://github.com/./team-x.git" },
		"slash in name":       func(l *RepoLinks) { l.FullName = "faithtech-builds/team-x/../../x" },
		"option-looking name": func(l *RepoLinks) { l.Name, l.FullName, l.CloneURL = "--x", "o/--x", "https://github.com/o/--x.git" },
	}
	for name, spoil := range cases {
		t.Run(name, func(t *testing.T) {
			ran = nil
			links := good()
			spoil(&links)
			api.set(func(r *TeamRepo) {
				*r = TeamRepo{Stage: "ready", Repository: &links, Invite: RepoInvite{Status: "accepted", GitHubLogin: "daniel-pcdemo-x9"}}
			})
			done, err := s.Check(ctx)
			if done || err != nil {
				t.Fatalf("check: %v %v", done, err)
			}
			if err := s.Apply(ctx); err == nil || !strings.Contains(err.Error(), "won't use") {
				t.Fatalf("apply should refuse: %v", err)
			}
			if r := inspectRepo(ctx, repoEnv{home: l.home, creatorDir: l.creatorDir, server: api.srv.URL, token: "pcb_test", tools: tools}); !errors.Is(r.Err, ErrUnsafeRepo) {
				t.Fatalf("doctor's look: %v", r.Err)
			}
			if len(ran) != 0 {
				t.Fatalf("git ran with a refused address: %v", ran)
			}
		})
	}
	// The good one does reach git, with only HTTPS allowed and "--" before the address.
	ran = nil
	links := good()
	api.set(func(r *TeamRepo) {
		*r = TeamRepo{Stage: "ready", Repository: &links, Invite: RepoInvite{Status: "accepted"}}
	})
	_, _ = s.Check(ctx)
	if len(ran) == 0 || !strings.Contains(ran[0], "-c protocol.allow=never -c protocol.https.allow=always ls-remote --symref -- https://github.com/faithtech-builds/team-x.git HEAD") {
		t.Fatalf("probe: %v", ran)
	}
	// The stand-in override is refused unless both it and the server are on this computer.
	t.Setenv(EnvGitHubURL, "https://evil.example")
	if _, err := githubBase(api.srv.URL); !errors.Is(err, ErrUnsafeRepo) {
		t.Fatalf("non-local override: %v", err)
	}
	t.Setenv(EnvGitHubURL, "http://127.0.0.1:9")
	if _, err := githubBase("https://pathcreators.example"); !errors.Is(err, ErrUnsafeRepo) {
		t.Fatalf("override with a remote server: %v", err)
	}
	if base, err := githubBase(api.srv.URL); err != nil || base != "http://127.0.0.1:9" {
		t.Fatalf("local override: %s %v", base, err)
	}
}

func TestProtocolArgs(t *testing.T) {
	t.Setenv(EnvGitHubURL, "")
	for addr, want := range map[string]string{
		"https://github.com/o/r.git": "protocol.https.allow=always",
		"git@github.com:o/r.git":     "protocol.ssh.allow=always",
		"http://127.0.0.1:9/o/r.git": "",
		"file:///tmp/r.git":          "",
		"ext::sh -c x":               "",
	} {
		got := strings.Join(protoArgs(addr), " ")
		if !strings.HasPrefix(got, "-c protocol.allow=never") || (want != "" && !strings.Contains(got, want)) || (want == "" && strings.Count(got, "-c") != 1) {
			t.Errorf("%s: %s", addr, got)
		}
	}
	t.Setenv(EnvGitHubURL, "http://127.0.0.1:9")
	if got := strings.Join(protoArgs("http://127.0.0.1:9/o/r.git"), " "); !strings.Contains(got, "protocol.http.allow=always") {
		t.Errorf("stand-in: %s", got)
	}
}

// The folder comes from the server's repository name: it stays inside ~/PathCreators unless
// the builder chose one.
func TestRepoFolderStaysInsidePathCreators(t *testing.T) {
	l := newLaptop(t)
	e := repoEnv{home: l.home, creatorDir: l.creatorDir}
	links := &RepoLinks{Name: "team-x", FullName: "o/team-x"}
	if path, where, err := e.folderFor(links, nil); err != nil || where != "default" || path != filepath.Join(l.home, "PathCreators", "team-x") {
		t.Fatalf("default: %s %s %v", path, where, err)
	}
	outside := filepath.Join(l.home, "elsewhere")
	if _, _, err := e.folderFor(links, &repoRecord{Path: outside, FullName: "o/team-x"}); err == nil {
		t.Fatal("a recorded folder outside ~/PathCreators that the builder didn't choose")
	}
	if path, _, err := e.folderFor(links, &repoRecord{Path: outside, FullName: "o/team-x", Chosen: true}); err != nil || path != outside {
		t.Fatalf("chosen: %s %v", path, err)
	}
	// A link inside ~/PathCreators pointing out of it.
	if err := os.MkdirAll(filepath.Join(l.home, "PathCreators"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(t.TempDir(), filepath.Join(l.home, "PathCreators", "team-x")); err != nil {
		t.Fatal(err)
	}
	if _, _, err := e.folderFor(links, nil); err == nil || !strings.Contains(err.Error(), "isn't inside it") {
		t.Fatalf("link out: %v", err)
	}
	if _, _, err := e.folderFor(&RepoLinks{Name: "..", FullName: "o/.."}, nil); !errors.Is(err, ErrUnsafeRepo) {
		t.Fatalf("dot-dot: %v", err)
	}
}

// GitHub unreachable: a healthy clone is left alone, no browser sign-in starts, and doctor's
// look says unreachable (not a sign-in problem).
func TestNetworkFaultsAreNotSignInProblems(t *testing.T) {
	skipOnWindows(t)
	ctx := context.Background()
	host := newGitHost(t)
	full := "faithtech-builds/team-n"
	host.create(full)
	host.tokens["daniel-pcdemo-x9"] = "tok"
	host.allow(full, "daniel-pcdemo-x9")
	l := newLaptop(t)
	l.withCredentials(t, "daniel-pcdemo-x9", "tok")
	l.script(t, "gh", "exit 1\n") // a signed-out GitHub CLI: it must not be offered
	api := newRepoServer(t)
	api.set(func(r *TeamRepo) { *r = readyRepo(host, full, "accepted") })
	s := repoStepFor(l, api.srv.URL)
	if _, err := framework.Run(ctx, []framework.Step{s}, framework.Options{}); err != nil {
		t.Fatal(err)
	}
	folder := DefaultRepoFolder(l.home, "team-n")
	before := gitRun(t, folder, "rev-parse", "HEAD")

	host.srv.Close() // GitHub goes away
	interactive := 0
	tools := realRepoTools()
	tools.terminal = func() bool { return true }
	tools.interactive = func(context.Context, string, string, ...string) error { interactive++; return nil }
	s.env = func() (repoEnv, error) {
		return repoEnv{home: l.home, creatorDir: l.creatorDir, server: api.srv.URL, token: "pcb_test", tools: tools}, nil
	}
	captureNotes(t)
	if done, err := s.Check(ctx); !done || err != nil {
		t.Fatalf("a healthy clone while GitHub is unreachable: %v %v", done, err)
	}
	if got := gitRun(t, folder, "rev-parse", "HEAD"); got != before {
		t.Fatal("the clone changed")
	}
	r := inspectRepo(ctx, repoEnv{home: l.home, creatorDir: l.creatorDir, server: api.srv.URL, token: "pcb_test", tools: tools})
	if !r.Unreachable || !r.OriginMatches || !r.BranchPresent || r.DefaultBranch != "main" {
		t.Fatalf("doctor's look: %+v", r)
	}
	// A fresh clone can't start either, and says to try later instead of signing in.
	if err := os.RemoveAll(folder); err != nil {
		t.Fatal(err)
	}
	p := findAuth(ctx, tools, host.url(full))
	if p.kind != authUnreachable {
		t.Fatalf("auth while unreachable: %v", p.kind)
	}
	if err := s.Apply(ctx); err == nil || !strings.Contains(err.Error(), "can't be reached") || !strings.Contains(err.Error(), "later") {
		t.Fatalf("clone while unreachable: %v", err)
	}
	if interactive != 0 {
		t.Fatal("a browser sign-in started for a network fault")
	}
}

func TestGCMIsFoundThroughGit(t *testing.T) {
	ctx := context.Background()
	l := newLaptop(t)
	tools := realRepoTools()
	if got := findGCM(ctx, tools); got != "" {
		t.Fatalf("no GCM: %q", got)
	}
	// Git for Windows configures it as a helper (it isn't on PATH there).
	gitRun(t, "", "config", "--file", l.gitconfig, "credential.helper", "manager-core")
	if got := findGCM(ctx, tools); got != "manager-core" {
		t.Fatalf("configured: %q", got)
	}
}
