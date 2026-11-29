package steps

// Git on the builder's computer, for the repository step (repo.go), "creator doctor" and
// "creator repo": run git without ever prompting, compare remotes, look at a clone, and find
// how git can sign in to GitHub as the builder.
//
// Creator never handles a GitHub password or token. Git signs in with what the builder
// already has (a credential helper, the GitHub CLI, Git Credential Manager, an SSH key);
// when there is nothing, setup offers the GitHub CLI's or Git Credential Manager's browser
// sign-in, and says what to install when neither is there.

import (
	"bytes"
	"context"
	"errors"
	"fmt"
	"io/fs"
	"net/url"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

// repoTools runs programs for the repository code. Tests replace it.
type repoTools struct {
	lookPath func(name string) (string, error)
	// run runs a program without a terminal: git never prompts, SSH never asks. It returns
	// the combined output.
	run func(ctx context.Context, dir, name string, args ...string) (string, error)
	// interactive runs a program attached to this terminal (a browser sign-in that may ask
	// a question).
	interactive func(ctx context.Context, dir, name string, args ...string) error
	// terminal reports whether a person can answer questions here.
	terminal func() bool
}

func realRepoTools() repoTools {
	return repoTools{
		lookPath:    exec.LookPath,
		run:         runQuiet,
		interactive: runAttached,
		terminal:    func() bool { return stdinIsTerminal(os.Stdin) },
	}
}

// quietGitEnv keeps git, Git Credential Manager and SSH from asking anything: a check must
// never hang waiting for a password nobody will type. SSH gets batch mode only when the
// builder hasn't configured their own SSH command (GIT_SSH_COMMAND, GIT_SSH, core.sshCommand).
func quietGitEnv(dir string, network bool) []string {
	env := append(os.Environ(), "GIT_TERMINAL_PROMPT=0", "GCM_INTERACTIVE=never", "LC_ALL=C")
	if network && os.Getenv("GIT_SSH_COMMAND") == "" && os.Getenv("GIT_SSH") == "" && !sshCommandConfigured(dir) {
		env = append(env, "GIT_SSH_COMMAND=ssh -o BatchMode=yes -o ConnectTimeout=10")
	}
	return env
}

func sshCommandConfigured(dir string) bool {
	c := exec.Command("git", "config", "--get", "core.sshCommand")
	c.Dir = dir
	out, err := c.Output()
	return err == nil && strings.TrimSpace(string(out)) != ""
}

// workDir is where a program runs: the given folder, or the temporary folder (never the
// folder creator happens to be started in, whose git settings could be anyone's).
func workDir(dir string) string {
	if dir == "" {
		return os.TempDir()
	}
	return dir
}

func runQuiet(ctx context.Context, dir, name string, args ...string) (string, error) {
	if _, ok := ctx.Deadline(); !ok {
		var cancel context.CancelFunc
		ctx, cancel = context.WithTimeout(ctx, 2*time.Minute)
		defer cancel()
	}
	network := false
	for _, a := range args {
		if a == "ls-remote" || a == "clone" || a == "fetch" {
			network = true
		}
	}
	c := exec.CommandContext(ctx, name, args...)
	c.Dir = workDir(dir)
	c.Env = quietGitEnv(c.Dir, network)
	c.Stdin = nil
	out, err := c.CombinedOutput()
	if ctx.Err() != nil {
		return strings.TrimSpace(string(out)), fmt.Errorf("timed out: %w", ctx.Err())
	}
	return strings.TrimSpace(string(out)), err
}

func runAttached(ctx context.Context, dir, name string, args ...string) error {
	c := exec.CommandContext(ctx, name, args...)
	c.Dir = workDir(dir)
	c.Stdin, c.Stdout, c.Stderr = os.Stdin, os.Stdout, os.Stderr
	return c.Run()
}

func stdinIsTerminal(f *os.File) bool {
	info, err := f.Stat()
	if err != nil || info.Mode()&os.ModeCharDevice == 0 {
		return false
	}
	if null, err := os.Stat(os.DevNull); err == nil && os.SameFile(info, null) {
		return false
	}
	return true
}

func (t repoTools) git(ctx context.Context, dir string, args ...string) (string, error) {
	return t.run(ctx, dir, "git", args...)
}

// --- remotes ---------------------------------------------------------------------------------

// repoKey reduces a git remote address to host/owner/name in lower case, so the HTTPS and SSH
// forms of one GitHub repository compare equal, with or without ".git", a trailing slash or
// a user name.
func repoKey(raw string) string {
	raw = strings.TrimSpace(raw)
	if raw == "" {
		return ""
	}
	var host, path string
	if !strings.Contains(raw, "://") {
		// scp-like: [user@]host:owner/name (not a Windows drive letter or a plain path)
		if at, rest, ok := strings.Cut(raw, ":"); ok && len(at) > 1 && !strings.ContainsAny(at, `/\`) {
			host = at
			if i := strings.LastIndex(host, "@"); i >= 0 {
				host = host[i+1:]
			}
			path = rest
		} else {
			path = filepath.ToSlash(raw)
		}
	} else {
		u, err := url.Parse(raw)
		if err != nil {
			return strings.ToLower(raw)
		}
		host, path = u.Host, u.Path
		if u.Scheme == "file" {
			host = ""
		}
	}
	path = strings.TrimSuffix(strings.Trim(path, "/"), ".git")
	return strings.ToLower(strings.Trim(host+"/"+path, "/"))
}

// sameRepo reports whether two remote addresses name the same repository.
func sameRepo(a, b string) bool { return a != "" && repoKey(a) == repoKey(b) }

// redact drops a user name and password (a token) from an address before it is shown.
func redact(raw string) string {
	u, err := url.Parse(raw)
	if err == nil && u.User == nil {
		return raw
	}
	if err == nil {
		u.User = nil
		return u.String()
	}
	return userInfo.ReplaceAllString(raw, "://")
}

var userInfo = regexp.MustCompile(`://[^/]*@`)

// RedactURL is redact for doctor and other commands.
func RedactURL(raw string) string { return redact(raw) }

// protoArgs are git's -c options that allow only the transport this address needs: HTTPS
// (or SSH) to GitHub, plain HTTP only to the local stand-in. Anything else (file://, ext::...)
// is refused by git itself.
func protoArgs(address string) []string {
	args := []string{"-c", "protocol.allow=never"}
	if strings.HasPrefix(address, "git@github.com:") {
		return append(args, "-c", "protocol.ssh.allow=always")
	}
	u, err := url.Parse(address)
	switch {
	case err != nil:
	case u.Scheme == "https":
		args = append(args, "-c", "protocol.https.allow=always")
	case u.Scheme == "http" && isLoopback(u.Hostname()) && os.Getenv(EnvGitHubURL) != "":
		args = append(args, "-c", "protocol.http.allow=always")
	}
	return args
}

// sshAddress is the SSH form of a github.com HTTPS address (git@github.com:owner/name.git).
// Other hosts get none: SSH is only tried where GitHub serves it.
func sshAddress(httpsURL string) (string, bool) {
	u, err := url.Parse(httpsURL)
	if err != nil || u.Scheme != "https" || !strings.EqualFold(u.Host, "github.com") {
		return "", false
	}
	path := strings.Trim(u.Path, "/")
	if !strings.HasSuffix(path, ".git") {
		path += ".git"
	}
	return "git@github.com:" + path, true
}

func hostOf(raw string) string {
	if u, err := url.Parse(raw); err == nil && u.Host != "" {
		return u.Host
	}
	return "github.com"
}

// --- a folder on this computer ------------------------------------------------------------------

type folderState struct {
	exists bool
	isDir  bool
	empty  bool
	isRepo bool   // the top of a git working copy
	origin string // its "origin" remote, if any
}

func inspectFolder(ctx context.Context, t repoTools, path string) (folderState, error) {
	info, err := os.Stat(path)
	if errors.Is(err, fs.ErrNotExist) {
		return folderState{}, nil
	}
	if err != nil {
		return folderState{}, err
	}
	st := folderState{exists: true, isDir: info.IsDir()}
	if !st.isDir {
		return st, nil
	}
	entries, err := os.ReadDir(path)
	if err != nil {
		return st, err
	}
	st.empty = len(entries) == 0
	if _, err := os.Stat(filepath.Join(path, ".git")); err != nil {
		return st, nil
	}
	top, err := t.git(ctx, path, "rev-parse", "--show-toplevel")
	if err != nil || !sameFolder(top, path) {
		return st, nil
	}
	st.isRepo = true
	st.origin, _ = t.git(ctx, path, "config", "--get", "remote.origin.url")
	return st, nil
}

func sameFolder(a, b string) bool {
	ia, err1 := os.Stat(a)
	ib, err2 := os.Stat(b)
	return err1 == nil && err2 == nil && os.SameFile(ia, ib)
}

// remoteHead asks a remote (a name such as "origin", or an address) for its default branch
// and the commit it points at. It needs the builder's GitHub sign-in for a private repo, so
// it is also the test that git can sign in. address is the remote's address (for "origin",
// the clone's origin), which decides the transports git may use.
func remoteHead(ctx context.Context, t repoTools, dir, remote, address string, gitArgs ...string) (branch, sha string, err error) {
	args := append(append(protoArgs(address), gitArgs...), "ls-remote", "--symref", "--", remote, "HEAD")
	out, err := t.git(ctx, dir, args...)
	if err != nil {
		return "", "", gitProblem(out, err)
	}
	for _, line := range strings.Split(out, "\n") {
		fields := strings.Fields(line)
		switch {
		case len(fields) == 3 && fields[0] == "ref:" && fields[2] == "HEAD":
			branch = strings.TrimPrefix(fields[1], "refs/heads/")
		case len(fields) == 2 && fields[1] == "HEAD" && isSHA(fields[0]):
			sha = fields[0]
		}
	}
	if branch != "" && !safeBranch(branch) {
		return "", "", fmt.Errorf("GitHub named a default branch Creator won't use (%q)", printable(branch))
	}
	return branch, sha, nil
}

var shaPattern = regexp.MustCompile(`^[0-9a-f]{40}([0-9a-f]{24})?$`)

func isSHA(s string) bool { return shaPattern.MatchString(s) }

var branchPattern = regexp.MustCompile(`^[A-Za-z0-9._/-]+$`)

func safeBranch(b string) bool {
	return branchPattern.MatchString(b) && !strings.HasPrefix(b, "-") && !strings.Contains(b, "..")
}

// GitError is a git failure, sorted: the network (GitHub unreachable: try later, change
// nothing) or not (GitHub refused the sign-in, or something else).
type GitError struct {
	Network bool
	Msg     string
}

func (e *GitError) Error() string { return e.Msg }

// IsNetworkError reports whether err means GitHub couldn't be reached at all.
func IsNetworkError(err error) bool {
	var g *GitError
	return errors.As(err, &g) && g.Network
}

// gitProblem turns git's output into a short, sorted reason for a person.
func gitProblem(out string, err error) error {
	lines := strings.Split(strings.TrimSpace(out), "\n")
	last := ""
	for i := len(lines) - 1; i >= 0; i-- {
		if l := strings.TrimSpace(lines[i]); l != "" {
			last = printable(l)
			break
		}
	}
	lower := strings.ToLower(out + " " + err.Error())
	has := func(words ...string) bool {
		for _, w := range words {
			if strings.Contains(lower, w) {
				return true
			}
		}
		return false
	}
	switch {
	case errors.Is(err, exec.ErrNotFound):
		return &GitError{Msg: "git isn't installed on this computer"}
	case has("terminal prompts disabled", "could not read username", "could not read password",
		"authentication failed", "permission denied", "returned error: 401", "returned error: 403",
		"returned error: 404", "repository not found", "not found"):
		return &GitError{Msg: fmt.Sprintf("GitHub didn't let git in as you (%s)", last)}
	case has("could not resolve host", "could not resolve hostname", "failed to connect",
		"connection refused", "connection timed out", "timed out", "network is unreachable",
		"no route to host", "couldn't connect to server", "connection reset",
		"temporary failure in name resolution", "ssl", "tls", "proxy", "deadline exceeded"):
		return &GitError{Network: true, Msg: fmt.Sprintf("GitHub can't be reached from this computer right now (%s)", last)}
	case last != "":
		return &GitError{Msg: last}
	}
	return &GitError{Msg: err.Error()}
}

func (t repoTools) clean(ctx context.Context, dir string) bool {
	out, err := t.git(ctx, dir, "status", "--porcelain")
	return err == nil && out == ""
}

func (t repoTools) rev(ctx context.Context, dir, ref string) string {
	out, err := t.git(ctx, dir, "rev-parse", "--verify", "--quiet", "--end-of-options", ref+"^{commit}")
	if err != nil {
		return ""
	}
	return out
}

func (t repoTools) currentBranch(ctx context.Context, dir string) string {
	out, _ := t.git(ctx, dir, "symbolic-ref", "--quiet", "--short", "HEAD")
	return out
}

func (t repoTools) ancestor(ctx context.Context, dir, a, b string) bool {
	_, err := t.git(ctx, dir, "merge-base", "--is-ancestor", "--", a, b)
	return err == nil
}

// --- signing git in to GitHub ---------------------------------------------------------------------

type authKind string

const (
	authExisting authKind = "existing" // git already signs in (a credential helper, gh setup-git, GCM...)
	authSSH      authKind = "ssh"      // the builder's SSH key reaches the repository
	authGH       authKind = "gh"       // the GitHub CLI is signed in; git uses it for this clone
	authGHLogin  authKind = "gh-login" // the GitHub CLI is there but not signed in: browser sign-in
	authGCM      authKind = "gcm"      // Git Credential Manager: it opens the browser itself
	authNone     authKind = "none"     // nothing to sign in with
	// authUnreachable: GitHub can't be reached at all. Nothing is signed in or changed: a
	// network fault is never a reason for a browser sign-in.
	authUnreachable authKind = "unreachable"
)

// authPlan is how git will sign in to GitHub for the repository.
type authPlan struct {
	kind   authKind
	url    string // the address to use (HTTPS, or SSH for authSSH)
	helper string // a credential helper to use for this clone only ("" for none)
	ghPath string
	reason string // why the existing sign-in didn't work
}

// helperArgs are git's -c options that make it use only p.helper.
func (p authPlan) helperArgs() []string {
	if p.helper == "" {
		return nil
	}
	return []string{"-c", "credential.helper=", "-c", "credential.helper=" + p.helper}
}

// ghHelper is the credential helper value for the GitHub CLI (what "gh auth setup-git"
// writes), quoted for the shell git runs it in.
func ghHelper(ghPath string) string {
	return "!" + quoteArg(filepath.ToSlash(ghPath), "linux") + " auth git-credential"
}

// findAuth finds how git can read httpsURL as the builder, without asking anything:
// the existing sign-in, then SSH (github.com), then a signed-in GitHub CLI. Otherwise it
// returns the browser sign-in that is available (GitHub CLI, Git Credential Manager), or
// authNone. If GitHub can't be reached at all it returns authUnreachable.
func findAuth(ctx context.Context, t repoTools, httpsURL string) authPlan {
	_, _, err := remoteHead(ctx, t, "", httpsURL, httpsURL)
	if err == nil {
		return authPlan{kind: authExisting, url: httpsURL}
	}
	if IsNetworkError(err) {
		return authPlan{kind: authUnreachable, url: httpsURL, reason: err.Error()}
	}
	reason := err.Error()
	if ssh, ok := sshAddress(httpsURL); ok {
		if _, lookErr := t.lookPath("ssh"); lookErr == nil {
			if _, _, err := remoteHead(ctx, t, "", ssh, ssh); err == nil {
				return authPlan{kind: authSSH, url: ssh}
			}
		}
	}
	if gh, lookErr := t.lookPath("gh"); lookErr == nil {
		if _, err := t.run(ctx, "", gh, "auth", "status", "--hostname", hostOf(httpsURL)); err == nil {
			p := authPlan{kind: authGH, url: httpsURL, helper: ghHelper(gh), ghPath: gh, reason: reason}
			if _, _, err := remoteHead(ctx, t, "", httpsURL, httpsURL, p.helperArgs()...); err == nil {
				return p
			}
			p.kind, p.reason = authNone, "the GitHub CLI (gh) is signed in to an account that can't open this repository"
			return p
		}
		return authPlan{kind: authGHLogin, url: httpsURL, helper: ghHelper(gh), ghPath: gh, reason: reason}
	}
	if helper := findGCM(ctx, t); helper != "" {
		return authPlan{kind: authGCM, url: httpsURL, helper: helper, reason: reason}
	}
	return authPlan{kind: authNone, url: httpsURL, reason: reason}
}

// findGCM returns the credential helper value for Git Credential Manager, or "". Git for
// Windows ships it inside git's own folder (not on PATH), so git is asked first; then the
// builder's configured helpers; then PATH.
func findGCM(ctx context.Context, t repoTools) string {
	if _, err := t.git(ctx, "", "credential-manager", "--version"); err == nil {
		return "manager"
	}
	if out, err := t.git(ctx, "", "config", "--get-all", "credential.helper"); err == nil {
		for _, h := range strings.Split(out, "\n") {
			h = strings.TrimSpace(h)
			if strings.Contains(strings.ToLower(h), "manager") {
				return h
			}
		}
	}
	for _, name := range []string{"git-credential-manager", "git-credential-manager-core"} {
		if _, err := t.lookPath(name); err == nil {
			return strings.TrimPrefix(name, "git-credential-")
		}
	}
	return ""
}

// describe is one preview line for the plan; login is the GitHub account the builder must use.
func (p authPlan) describe(login string) string {
	as := "your GitHub account"
	if login != "" {
		as = "GitHub as " + login
	}
	switch p.kind {
	case authExisting:
		return "git signs in to GitHub with the sign-in already on this computer"
	case authSSH:
		return "git signs in to GitHub with your SSH key"
	case authGH:
		return "git signs in through the GitHub CLI (gh), which is already signed in; saved in the repository's own git settings only"
	case authGHLogin:
		return fmt.Sprintf("will run the GitHub CLI's browser sign-in (gh auth login --web): approve it in your browser, signed in to %s", as)
	case authGCM:
		return fmt.Sprintf("git signs in through Git Credential Manager, which opens your browser the first time: sign in to %s", as)
	case authUnreachable:
		return fmt.Sprintf("%s. Setup will try again when you run it later", p.reason)
	}
	return "git can't sign in to GitHub as you yet (see below)"
}

// noAuthHelp says what to install when git has no way to sign in.
func noAuthHelp(p authPlan, login string) string {
	var b bytes.Buffer
	if p.reason != "" {
		fmt.Fprintf(&b, "git can't sign in to GitHub as you yet: %s.\n", p.reason)
	} else {
		b.WriteString("git can't sign in to GitHub as you yet.\n")
	}
	as := "your GitHub account"
	if login != "" {
		as = "the GitHub account " + login
	}
	fmt.Fprintf(&b, "      Sign git in to GitHub as %s with one of these, then run creator setup again:\n", as)
	b.WriteString("        - the GitHub CLI: install it from https://cli.github.com, then run: gh auth login --web\n")
	b.WriteString("        - Git Credential Manager (included with Git for Windows): https://github.com/git-ecosystem/git-credential-manager\n")
	b.WriteString("        - an SSH key added to GitHub: https://docs.github.com/authentication/connecting-to-github-with-ssh\n")
	b.WriteString("      PathCreators never asks for or keeps your GitHub password.")
	return b.String()
}

// signIn runs the browser sign-in a plan needs (only authGHLogin asks for one up front; Git
// Credential Manager opens the browser itself during the clone). It returns the plan to use.
func signIn(ctx context.Context, t repoTools, p authPlan, login string) (authPlan, error) {
	switch p.kind {
	case authUnreachable:
		return p, fmt.Errorf("%s. Check your internet connection, then run creator setup again later", p.reason)
	case authNone:
		return p, errors.New(noAuthHelp(p, login))
	case authGHLogin:
		host := hostOf(p.url)
		if !t.terminal() {
			return p, fmt.Errorf("git needs to sign in to GitHub as you, and that is done in your browser. Run this in a terminal, approve it in your browser, then run creator setup again:\n        gh auth login --hostname %s --git-protocol https --web", host)
		}
		as := ""
		if login != "" {
			as = ", signed in to GitHub as " + login
		}
		note("Starting the GitHub CLI's browser sign-in. Approve it in your browser%s.", as)
		if err := t.interactive(ctx, "", p.ghPath, "auth", "login", "--hostname", host, "--git-protocol", "https", "--web"); err != nil {
			return p, fmt.Errorf("the GitHub sign-in didn't finish (%v). Run creator setup again to retry", err)
		}
		p.kind = authGH
		if _, _, err := remoteHead(ctx, t, "", p.url, p.url, p.helperArgs()...); err != nil {
			return p, fmt.Errorf("you're signed in to the GitHub CLI, but that account can't open the repository (%v). Sign in as %s: gh auth login --web", err, nonEmpty(login, "the account your invitation is for"))
		}
	case authGCM:
		if !t.terminal() {
			return p, errors.New("git needs to sign in to GitHub as you through Git Credential Manager, which opens your browser. Run creator setup in a terminal")
		}
	}
	return p, nil
}

func nonEmpty(s, fallback string) string {
	if s == "" {
		return fallback
	}
	return s
}
