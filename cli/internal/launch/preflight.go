package launch

// The pre-flight that runs on every launch (CRT-02): Claude Code installed, signed in,
// PathCreators reachable, inside the event window, AI access and budget left, the AI gateway
// reachable, the FaithTech plugin and skill at the event's pinned version, the team repo on
// this computer. It fixes what it can (the plugin) and gives one plain next step for the rest.
// A Fail stops the launch; a Warn is shown and the session still starts.

import (
	"context"
	"errors"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/faithtech/pathcreators/cli/internal/release"
)

// Outcome of one pre-flight check.
type Outcome string

// Outcomes, best first.
const (
	OK    Outcome = "ok"
	Fixed Outcome = "fixed"
	Warn  Outcome = "warn"
	Fail  Outcome = "fail"
)

// Check is one pre-flight line.
type Check struct {
	ID      string  `json:"id"`
	Outcome Outcome `json:"outcome"`
	Message string  `json:"-"`
	Next    string  `json:"-"`
}

// Env is everything the pre-flight and the launch need from this computer. Tests fill it
// with fakes.
type Env struct {
	Server     string
	CreatorDir string // config.Dir(): settings, setup record, the plugin marketplace
	CacheDir   string // the user cache folder: status cache, session settings, session log
	Exe        string // this creator, symlinks resolved
	Home       string
	Version    string // this creator's version

	// Token is the saved builder token. A *FetchError with ErrKindNoSignIn means none.
	Token func() (string, error)
	Cache *Cache
	// Gateway is the AI gateway address the server vouches for (or the local override).
	Gateway func(ctx context.Context) (string, error)
	// Probe checks that url answers (the gateway's /healthz).
	Probe    func(ctx context.Context, url string) error
	Fetcher  *release.Fetcher
	LookPath func(string) (string, error)
	Getwd    func() (string, error)
	Git      func(ctx context.Context, dir string, args ...string) (string, error)
	// RepoFolders are where setup keeps the team repository's clone, best first.
	RepoFolders func(fullName, name string) []string
	Now         func() time.Time
}

// Plan is the pre-flight's result and what the launch needs from it.
type Plan struct {
	Checks    []Check
	Status    *Status
	Claude    string // path of claude
	Gateway   string
	PluginDir string // "" when there is no plugin to load
	Plugin    string // its version
	RepoDir   string
}

// Failed reports whether any check failed (the launch must not go ahead).
func (p *Plan) Failed() bool {
	for _, c := range p.Checks {
		if c.Outcome == Fail {
			return true
		}
	}
	return false
}

func (p *Plan) add(id string, o Outcome, msg, next string) {
	p.Checks = append(p.Checks, Check{ID: id, Outcome: o, Message: msg, Next: next})
}

// Preflight runs the checks. It stops early only where later checks can't mean anything.
func Preflight(ctx context.Context, e *Env) *Plan {
	p := &Plan{}
	// The gateway check needs only the network: start it now, it takes the longest.
	var gw struct {
		sync.WaitGroup
		url string
		err error
	}
	gw.Add(1)
	go func() {
		defer gw.Done()
		cctx, cancel := context.WithTimeout(ctx, 4*time.Second)
		defer cancel()
		gw.url, gw.err = e.Gateway(cctx)
		if gw.err == nil {
			gw.err = e.Probe(cctx, gw.url+"/healthz")
		}
	}()
	defer gw.Wait()

	if path, err := e.LookPath("claude"); err != nil {
		p.add("claude", Fail, "Claude Code isn't installed on this computer.", "creator setup --install-claude-code")
	} else {
		p.Claude = path
		p.add("claude", OK, "Claude Code is installed.", "")
	}

	if _, err := e.Token(); err != nil {
		var fe *FetchError
		if errors.As(err, &fe) && fe.Kind == ErrKindNoSignIn {
			p.add("signin", Fail, "This computer isn't signed in to PathCreators.", "creator login")
		} else {
			p.add("signin", Fail, fmt.Sprintf("Your sign-in can't be used: %v.", err), "creator login")
		}
		return p
	}
	p.add("signin", OK, "Signed in.", "")

	res := e.Cache.Get(ctx)
	switch {
	case res.Err != nil && res.Err.Kind == ErrKindSignedOut:
		p.add("status", Fail, "PathCreators doesn't accept this computer's sign-in any more (it ended, or your team changed).", "creator login")
		return p
	case res.Status == nil:
		p.add("status", Fail, "Creator couldn't reach PathCreators to check your team.", "Check your internet connection, then run: creator doctor")
		return p
	case res.Err != nil:
		p.add("status", Warn, fmt.Sprintf("Creator couldn't reach PathCreators just now; using your team's status from %s ago.", Duration(res.Age)), "creator doctor")
	default:
		p.add("status", OK, fmt.Sprintf("Signed in as %s · Team %s · %s", res.Status.BuilderName, res.Status.Team.Name, res.Status.Event.Name), "")
	}
	st := res.Status
	p.Status = st

	now := e.Now()
	state, left, opensIn := st.Window(now)
	switch state {
	case WindowNotOpen:
		opens := st.Event.WindowOpensAt.Local().Format("15:04")
		p.add("window", Fail, fmt.Sprintf("Tonight's build hasn't started yet. It opens at %s (in %s).", opens, Duration(opensIn)), "Come back then and run: creator")
	case WindowClosed:
		p.add("window", Fail, "Tonight's event has ended, so AI access is closed. Your code is safe in your team's repository and on this computer. Plain git keeps working, so you can still commit and push.", "git push")
	default:
		o := OK
		if left < 30*time.Minute {
			o = Warn
		}
		p.add("window", o, fmt.Sprintf("%s left tonight.", Duration(left)), map[bool]string{true: "Commit and push your work soon so it's saved: git push", false: ""}[o == Warn])
	}

	if !st.AIAccess {
		p.add("access", Fail, "Your team doesn't have AI access yet (it isn't approved, or you're not one of its builders).", "Check your team page: "+st.TeamPageURL)
	}
	switch st.AI.Status {
	case "reached":
		p.add("budget", Fail, "Your team has used tonight's AI budget. The AI pair-builder is paused until your event manager adds more.", "Press Get help on your team page: "+st.TeamPageURL)
	case "near_limit":
		p.add("budget", Warn, st.AI.Message, "Agree with your team how to use what is left.")
	case "not_set_up":
		p.add("budget", Warn, st.AI.Message, "Check your team page: "+st.TeamPageURL)
	default:
		p.add("budget", OK, st.AI.Message, "")
	}

	gw.Wait()
	if gw.err != nil {
		p.add("gateway", Fail, "Creator couldn't reach the PathCreators AI gateway.", "Check your internet connection, then run: creator doctor")
	} else {
		p.Gateway = gw.url
		p.add("gateway", OK, "The AI gateway is reachable.", "")
	}

	pluginCheck(ctx, e, p)
	repoCheck(ctx, e, p)
	return p
}

func pluginCheck(ctx context.Context, e *Env, p *Plan) {
	dir := PluginDir(e.CreatorDir)
	have, haveErr := InstalledPluginVersion(dir)
	ref := p.Status.Plugin
	switch {
	case ref != nil && have == ref.Version:
		p.add("plugin", OK, fmt.Sprintf("FaithTech plugin v%s (tonight's version).", have), "")
	case ref != nil && haveErr == nil && !WantsPlugin(have, *ref):
		p.add("plugin", OK, fmt.Sprintf("FaithTech plugin v%s (newer than tonight's v%s, so it is kept).", have, ref.Version), "")
	case ref != nil:
		cctx, cancel := context.WithTimeout(ctx, 20*time.Second)
		err := InstallPlugin(cctx, e.Fetcher, *ref, e.CreatorDir)
		cancel()
		want := ref.Version
		if err == nil {
			have, haveErr = want, nil
			p.add("plugin", Fixed, fmt.Sprintf("Updated the FaithTech plugin to v%s (tonight's version).", want), "")
		} else if haveErr == nil {
			p.add("plugin", Warn, fmt.Sprintf("Couldn't update the FaithTech plugin to v%s (%v); using v%s for now.", want, err, have), "creator doctor")
		} else {
			p.add("plugin", Warn, fmt.Sprintf("Couldn't get the FaithTech plugin (%v); Claude Code starts without it.", err), "creator doctor")
		}
	case haveErr == nil:
		p.add("plugin", OK, fmt.Sprintf("FaithTech plugin v%s.", have), "")
	default:
		p.add("plugin", Warn, "This PathCreators server doesn't offer the FaithTech plugin yet; Claude Code starts without it.", "")
	}
	if haveErr != nil {
		return
	}
	p.PluginDir, p.Plugin = dir, have
	missing := []string{}
	for _, skill := range []string{"pathcreators-guide", "team-status", "help-me"} {
		if _, err := os.Stat(filepath.Join(dir, "skills", skill, "SKILL.md")); err != nil {
			missing = append(missing, skill)
		}
	}
	if len(missing) > 0 {
		p.add("skill", Warn, "The FaithTech skill is missing from the plugin ("+strings.Join(missing, ", ")+").", "creator doctor")
	} else {
		p.add("skill", OK, fmt.Sprintf("FaithTech skill v%s.", have), "")
	}
}

func repoCheck(ctx context.Context, e *Env, p *Plan) {
	cwd, err := e.Getwd()
	if err != nil {
		cwd = e.Home
	}
	p.RepoDir = cwd
	repo := p.Status.Repository
	if repo == nil {
		p.add("repo", Warn, "Your team hasn't created its repository yet, so Claude Code starts in this folder.", "Your team leader can create it on the team page: "+p.Status.TeamPageURL)
		return
	}
	if e.Git == nil {
		return
	}
	matches := func(dir string) (string, bool) {
		top, err := e.Git(ctx, dir, "rev-parse", "--show-toplevel")
		if err != nil {
			return "", false
		}
		top = strings.TrimSpace(top)
		remote, err := e.Git(ctx, top, "remote", "get-url", "origin")
		if err != nil {
			return "", false
		}
		return top, remoteIs(strings.TrimSpace(remote), repo.FullName, repo.Name)
	}
	if top, ok := matches(cwd); ok {
		p.RepoDir = top
		p.add("repo", OK, "Team code: "+Tilde(top, e.Home), "")
		return
	}
	var candidates []string
	if e.RepoFolders != nil {
		candidates = e.RepoFolders(repo.FullName, repo.Name)
	}
	for _, candidate := range candidates {
		if top, ok := matches(candidate); ok {
			p.RepoDir = top
			p.add("repo", OK, "Team code: "+Tilde(top, e.Home), "")
			return
		}
	}
	p.add("repo", Warn, "Your team's code isn't on this computer yet, so Claude Code starts in this folder.", "creator setup")
}

// remoteIs: does a git remote URL point at owner/name (https or ssh form)?
func remoteIs(remote, fullName, name string) bool {
	r := strings.ToLower(strings.TrimSuffix(strings.TrimSuffix(remote, "/"), ".git"))
	if fullName != "" {
		f := strings.ToLower(fullName)
		return strings.HasSuffix(r, "/"+f) || strings.HasSuffix(r, ":"+f)
	}
	return name != "" && strings.HasSuffix(r, "/"+strings.ToLower(name))
}

// Tilde shortens a path in the home folder to ~/…, for people.
func Tilde(path, home string) string {
	if home != "" && path == home {
		return "~"
	}
	if home != "" && strings.HasPrefix(path, home+string(filepath.Separator)) {
		return "~" + path[len(home):]
	}
	return path
}

// RunGit runs git in dir (bounded, no prompts).
func RunGit(ctx context.Context, dir string, args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	cmd := exec.CommandContext(ctx, "git", append([]string{"-C", dir}, args...)...)
	cmd.Env = append(os.Environ(), "GIT_TERMINAL_PROMPT=0")
	out, err := cmd.Output()
	return string(out), err
}

// Symbols per outcome, as the voice guide asks: never colour alone.
var symbols = map[Outcome]string{OK: "✓", Fixed: "✓", Warn: "!", Fail: "✕"}

// Report prints the pre-flight: one symbol per line, the next step on its own line.
// When the launch can't go ahead, only what stops it is shown, so the next step stands out.
func (p *Plan) Report(w io.Writer, verbose bool) {
	failed := p.Failed()
	for _, c := range p.Checks {
		if failed && c.Outcome != Fail && !verbose {
			continue
		}
		if c.Outcome == OK && !verbose && c.ID != "status" && c.ID != "plugin" && c.ID != "repo" {
			continue
		}
		fmt.Fprintf(w, "%s %s\n", symbols[c.Outcome], c.Message)
		if c.Next != "" && (c.Outcome == Warn || c.Outcome == Fail) {
			fmt.Fprintf(w, "  › %s\n", c.Next)
		}
	}
}
