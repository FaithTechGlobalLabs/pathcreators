package steps

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
)

// teamRepoStep gets the team's GitHub repository onto this computer (INS-06):
//
//  1. It asks PathCreators where the repository is and whether the builder's GitHub
//     invitation was accepted (repo_api.go). Until it is, setup stops with the invitation's
//     link, offers a new invitation ("creator repo resend-invite"), and asks the builder to
//     run setup again after accepting.
//  2. It makes sure git can sign in to GitHub as the builder (repo_git.go): the sign-in
//     already on this computer, an SSH key, the GitHub CLI, or a browser sign-in with the
//     GitHub CLI or Git Credential Manager. Creator never sees or keeps a GitHub credential.
//  3. It clones into ~/PathCreators/<repository> (another folder: "creator repo folder").
//     If the repository is already there, it checks the clone's origin and brings it up to
//     date only by fast-forward, and only when nothing of the builder's would change.
//
// Until the team has a repository there is nothing to get, and setup says so in the step's
// title without stopping (only the team leader can create it).
//
// The record (setup-state.json) holds where the clone is. Undo only forgets it: the clone is
// the team's work and is never deleted, by undo or by "creator uninstall".
type teamRepoStep struct {
	env func() (repoEnv, error) // tests replace it

	// waiting is why there is nothing to get yet, from the last Check (shown in the title).
	waiting string
}

const repoStepID = "team-repo"

func init() { framework.Register(&teamRepoStep{}) }

func (s *teamRepoStep) ID() string { return repoStepID }
func (s *teamRepoStep) Order() int { return 40 }
func (s *teamRepoStep) Title() string {
	if s.waiting != "" {
		return "Get your team's code repository onto this computer: " + s.waiting
	}
	return "Get your team's code repository onto this computer (git signs in as you on GitHub; undo keeps your code)"
}

// repoEnv is what the step needs to know about this computer.
type repoEnv struct {
	home       string
	creatorDir string
	server     string
	token      string
	http       *http.Client
	tools      repoTools
}

func (s *teamRepoStep) environment() (repoEnv, error) {
	if s.env != nil {
		return s.env()
	}
	home, err := os.UserHomeDir()
	if err != nil {
		return repoEnv{}, fmt.Errorf("can't find your home folder: %w", err)
	}
	sess, err := loadRepoSession(time.Now())
	if err != nil {
		return repoEnv{}, err
	}
	return repoEnv{
		home:       home,
		creatorDir: sess.creatorDir,
		server:     sess.server,
		token:      sess.token,
		tools:      realRepoTools(),
	}, nil
}

func (e repoEnv) api() repoAPI { return repoAPI{server: e.server, token: e.token, http: e.http} }

// --- where the clone goes -------------------------------------------------------------------

const repoFolderFile = "repo.json"

type repoFolderSetting struct {
	Folder string `json:"folder"`
}

// RepoFolderOverride is the folder chosen with "creator repo folder", or "".
func RepoFolderOverride() (string, error) {
	dir, err := config.Dir()
	if err != nil {
		return "", err
	}
	return folderOverride(dir)
}

func folderOverride(creatorDir string) (string, error) {
	data, err := os.ReadFile(filepath.Join(creatorDir, repoFolderFile))
	if errors.Is(err, fs.ErrNotExist) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	var s repoFolderSetting
	if err := json.Unmarshal(data, &s); err != nil {
		return "", fmt.Errorf("%s is damaged; run: creator repo folder --default", filepath.Join(creatorDir, repoFolderFile))
	}
	return s.Folder, nil
}

// SetRepoFolder saves the folder setup clones the team repository into ("" goes back to the
// default, ~/PathCreators/<repository>). It returns the absolute folder saved.
func SetRepoFolder(folder string) (string, error) {
	dir, err := config.Dir()
	if err != nil {
		return "", err
	}
	return setFolderOverride(dir, folder)
}

func setFolderOverride(creatorDir, folder string) (string, error) {
	path := filepath.Join(creatorDir, repoFolderFile)
	if strings.TrimSpace(folder) == "" {
		if err := os.Remove(path); err != nil && !errors.Is(err, fs.ErrNotExist) {
			return "", err
		}
		return "", nil
	}
	abs, err := expandFolder(folder)
	if err != nil {
		return "", err
	}
	if err := config.PrivateDir(creatorDir); err != nil {
		return "", err
	}
	data, _ := json.Marshal(repoFolderSetting{Folder: abs})
	return abs, writeFileAtomic(path, append(data, '\n'), 0o600)
}

func expandFolder(folder string) (string, error) {
	folder = strings.TrimSpace(folder)
	if folder == "~" || strings.HasPrefix(folder, "~/") || strings.HasPrefix(folder, `~\`) {
		home, err := os.UserHomeDir()
		if err != nil {
			return "", err
		}
		folder = filepath.Join(home, folder[1:])
	}
	return filepath.Abs(folder)
}

// DefaultRepoFolder is where setup clones a repository named name unless told otherwise.
func DefaultRepoFolder(home, name string) string {
	return filepath.Join(home, "PathCreators", name)
}

type repoRecord struct {
	Path          string `json:"path"`
	FullName      string `json:"full_name"`
	Origin        string `json:"origin"`
	ClonedBySetup bool   `json:"cloned_by_setup"`
	// Helper is the credential helper setup saved in the clone's own git settings (gh, GCM).
	Helper string `json:"credential_helper,omitempty"`
	// Chosen: the builder chose the folder (creator repo folder), so it may be anywhere.
	Chosen bool `json:"chosen,omitempty"`
}

// folderFor is where the repository goes (and where it says so: "override", "record" or
// "default"). Unless the builder chose the folder, it must stay inside ~/PathCreators: the
// repository's name comes from the server.
func (e repoEnv) folderFor(links *RepoLinks, rec *repoRecord) (string, string, error) {
	override, err := folderOverride(e.creatorDir)
	if err != nil {
		return "", "", err
	}
	path, where := DefaultRepoFolder(e.home, links.Name), "default"
	switch {
	case override != "":
		return override, "override", nil
	case rec != nil && rec.Path != "" && strings.EqualFold(rec.FullName, links.FullName):
		if rec.Chosen {
			return rec.Path, "record", nil
		}
		path, where = rec.Path, "record"
	}
	if !isSafeName(links.Name) {
		return "", "", fmt.Errorf("%w (its name isn't a plain folder name)", ErrUnsafeRepo)
	}
	if err := insideFolder(filepath.Join(e.home, "PathCreators"), path); err != nil {
		return "", "", err
	}
	return path, where, nil
}

// insideFolder checks that path is base or inside it, also after following any links in the
// parts that exist.
func insideFolder(base, path string) error {
	refuse := fmt.Errorf("setup only puts your team's repository inside %s unless you choose a folder (creator repo folder <folder>); %s isn't inside it", base, path)
	inside := func(b, p string) bool {
		rel, err := filepath.Rel(b, p)
		return err == nil && rel != ".." && !strings.HasPrefix(rel, ".."+string(filepath.Separator)) && !filepath.IsAbs(rel)
	}
	if !inside(filepath.Clean(base), filepath.Clean(path)) {
		return refuse
	}
	realBase := resolveExisting(base)
	if !inside(realBase, resolveExisting(path)) {
		return refuse
	}
	return nil
}

// resolveExisting follows links in the longest part of path that exists, and keeps the rest.
func resolveExisting(path string) string {
	path = filepath.Clean(path)
	rest := ""
	for p := path; ; p = filepath.Dir(p) {
		if real, err := filepath.EvalSymlinks(p); err == nil {
			return filepath.Join(real, rest)
		}
		if filepath.Dir(p) == p {
			return path
		}
		rest = filepath.Join(filepath.Base(p), rest)
	}
}

// --- the plan ----------------------------------------------------------------------------------

type repoPlanKind int

const (
	planDone   repoPlanKind = iota // nothing to do
	planWait                       // nothing to get yet (no repository, or the server doesn't offer it)
	planSignIn                     // the sign-in step comes first
	planStop                       // the builder must do something first (err says what)
	planClone                      // clone it
	planSync                       // a clone is there: remember it, fix git's sign-in, fast-forward
)

type repoPlan struct {
	kind  repoPlanKind
	repo  TeamRepo
	links RepoLinks
	path  string
	where string // "override", "record" or "default"
	auth  authPlan
	lines []string
	err   error // planStop: what the builder must do

	// planSync:
	origin     string
	needRecord bool
	needAuth   bool
	needFF     bool
	branch     string
	rec        *repoRecord
}

func (s *teamRepoStep) plan(ctx context.Context) (repoPlan, repoEnv, error) {
	e, err := s.environment()
	if err != nil {
		return repoPlan{}, e, err
	}
	var rec repoRecord
	hasRec, err := loadRecord(e.creatorDir, repoStepID, &rec)
	if err != nil {
		return repoPlan{}, e, err
	}
	var recp *repoRecord
	if hasRec {
		recp = &rec
	}

	// Without a sign-in, only learn whether this server offers repositories at all.
	if e.token == "" {
		_, err := repoAPI{server: e.server, http: e.http}.call(ctx, http.MethodGet, "")
		if errors.Is(err, ErrRepoNotOffered) {
			return repoPlan{kind: planWait, err: err}, e, nil
		}
		return repoPlan{kind: planSignIn, lines: []string{
			"once this computer is signed in (the step above), setup looks up your team's repository on GitHub and gets it onto this computer",
		}}, e, nil
	}
	repo, err := e.api().call(ctx, http.MethodGet, "")
	var apiErr *RepoAPIError
	switch {
	case errors.Is(err, ErrRepoNotOffered):
		return repoPlan{kind: planWait, err: err}, e, nil
	case errors.Is(err, ErrNotSignedIn):
		return repoPlan{kind: planSignIn, lines: []string{"PathCreators no longer accepts this computer's sign-in; the sign-in step renews it first"}}, e, nil
	case errors.Is(err, ErrUnsafeRepo):
		return stop(err), e, nil
	case errors.As(err, &apiErr):
		return stop(fmt.Errorf("PathCreators couldn't say where your team's repository is: %s", apiErr.Message)), e, nil
	case err != nil:
		// Offline: a clone setup already made is fine as it is.
		if recp != nil && s.cloneMatches(ctx, e, recp.Path, recp.Origin) {
			return repoPlan{kind: planDone}, e, nil
		}
		return stop(fmt.Errorf("%v. Check your internet connection, then run creator setup again", err)), e, nil
	}

	p := repoPlan{repo: repo, rec: recp}
	if repo.Repository == nil {
		p.kind, p.err = planWait, errors.New(waitingReason(repo.Stage))
		return p, e, nil
	}
	p.links = *repo.Repository
	login := repo.Invite.GitHubLogin

	if !repo.Invite.Accepted() {
		if why := cannotJoin(repo); why != "" {
			return stop(errors.New(why)), e, nil
		}
		// GitHub may know before PathCreators does: if git already gets in, they accepted.
		if _, _, err := remoteHead(ctx, e.tools, "", p.links.CloneURL, p.links.CloneURL); err != nil {
			lines := inviteHelp(repo)
			p.kind, p.lines, p.err = planStop, lines, errors.New(strings.Join(lines, "\n      "))
			return p, e, nil
		}
	}

	p.path, p.where, err = e.folderFor(&p.links, recp)
	if err != nil {
		return stop(err), e, nil
	}
	st, err := inspectFolder(ctx, e.tools, p.path)
	if err != nil {
		return stop(fmt.Errorf("can't look at %s: %v", p.path, err)), e, nil
	}
	other := "Move it, or choose another folder with: creator repo folder <folder>, then run creator setup again"
	switch {
	case st.isRepo && !sameRepo(st.origin, p.links.CloneURL):
		origin := redact(st.origin)
		if origin == "" {
			origin = "no origin"
		}
		return stop(fmt.Errorf("%s is a different git repository (%s), not your team's %s. Setup won't touch it. %s", p.path, origin, p.links.FullName, other)), e, nil
	case st.isRepo:
		return s.planSync(ctx, e, p), e, nil
	case st.exists && !st.isDir:
		return stop(fmt.Errorf("%s is a file, so your team's repository can't go there. %s", p.path, other)), e, nil
	case st.exists && !st.empty:
		return stop(fmt.Errorf("%s already exists and has other files in it, so setup won't put your team's repository there. %s", p.path, other)), e, nil
	}

	p.kind = planClone
	p.auth = findAuth(ctx, e.tools, p.links.CloneURL)
	p.lines = []string{fmt.Sprintf("will download your team's repository %s into %s (git clone)", p.links.FullName, p.path)}
	if p.where == "default" {
		p.lines = append(p.lines, "to put it somewhere else, run: creator repo folder <folder>, then run creator setup again")
	}
	if p.auth.kind == authNone {
		p.lines = append(p.lines, strings.Split(noAuthHelp(p.auth, login), "\n      ")...)
	} else {
		p.lines = append(p.lines, p.auth.describe(login))
	}
	if p.auth.kind == authUnreachable {
		p.err = fmt.Errorf("%s. Check your internet connection, then run creator setup again later", p.auth.reason)
	}
	p.lines = append(p.lines, "PathCreators never sees or keeps your GitHub password or token")
	return p, e, nil
}

func stop(err error) repoPlan {
	return repoPlan{kind: planStop, err: err, lines: []string{err.Error()}}
}

func (s *teamRepoStep) planSync(ctx context.Context, e repoEnv, p repoPlan) repoPlan {
	t := e.tools
	p.kind = planSync
	st, _ := inspectFolder(ctx, t, p.path)
	p.origin = st.origin
	p.needRecord = p.rec == nil || !sameFolder(p.rec.Path, p.path) || !strings.EqualFold(p.rec.FullName, p.links.FullName)
	login := p.repo.Invite.GitHubLogin

	branch, remoteSHA, err := remoteHead(ctx, t, p.path, "origin", st.origin)
	switch {
	case err != nil && IsNetworkError(err):
		// GitHub unreachable: the clone is left exactly as it is (nothing to sign in to).
		note("%v; %s is left as it is.", err, p.path)
	case err != nil:
		p.needAuth = true
		p.auth = findAuth(ctx, t, p.links.CloneURL)
		p.lines = append(p.lines, fmt.Sprintf("git can't reach your team's repository from %s right now (%v)", p.path, err))
		if p.auth.kind == authNone {
			p.lines = append(p.lines, strings.Split(noAuthHelp(p.auth, login), "\n      ")...)
		} else {
			p.lines = append(p.lines, p.auth.describe(login))
		}
	case branch != "" && remoteSHA != "":
		p.branch = branch
		local := t.rev(ctx, p.path, "refs/heads/"+branch)
		if local != "" && local != remoteSHA && t.currentBranch(ctx, p.path) == branch && t.clean(ctx, p.path) {
			if t.rev(ctx, p.path, remoteSHA) == "" || t.ancestor(ctx, p.path, local, remoteSHA) {
				p.needFF = true
				p.lines = append(p.lines, fmt.Sprintf("will bring %s up to date with the latest %s from GitHub (fast-forward only: nothing of yours is overwritten)", p.path, branch))
			}
		}
	}
	if p.needRecord {
		p.lines = append([]string{fmt.Sprintf("found your team's repository already at %s: setup will remember it (nothing in it is moved or deleted)", p.path)}, p.lines...)
	}
	if !p.needRecord && !p.needAuth && !p.needFF {
		p.kind = planDone
	}
	return p
}

func (s *teamRepoStep) cloneMatches(ctx context.Context, e repoEnv, path, origin string) bool {
	st, err := inspectFolder(ctx, e.tools, path)
	return err == nil && st.isRepo && sameRepo(st.origin, origin)
}

// waitingReason says why there is no repository to get yet.
func waitingReason(stage string) string {
	switch stage {
	case "not_approved":
		return "your team isn't approved yet, so it has no repository. Run creator setup again once it is"
	case "failed":
		return "creating your team's repository didn't work yet; your team leader can try again on the team page. Run creator setup again after that"
	case "creating":
		return "GitHub is creating your team's repository right now. Run creator setup again in a minute"
	}
	return "your team hasn't created its repository yet; your team leader does that on the team page (Create repository). Run creator setup again after that"
}

// cannotJoin is what stops a builder who can't accept anything yet.
func cannotJoin(repo TeamRepo) string {
	switch repo.Invite.Status {
	case "no_username":
		return "PathCreators doesn't know your GitHub username yet, so you can't be invited to your team's repository. Add it in your intake on the team page; you are invited within a few minutes. Then run creator setup again"
	case "username_unconfirmed":
		return "GitHub hasn't confirmed the username in your intake, so you can't be invited yet. Check it on the team page (it must be your GitHub login), then run creator setup again"
	case "account_gone":
		return "the GitHub account in your intake no longer exists. Give your current GitHub username in your intake on the team page, then run creator setup again"
	case "removing":
		return "you are leaving this team, so your access to its repository is being removed"
	}
	return ""
}

// inviteHelp tells a builder whose invitation isn't accepted exactly what to do.
func inviteHelp(repo TeamRepo) []string {
	links, inv := repo.Repository, repo.Invite
	as := "the GitHub account in your intake"
	if inv.GitHubLogin != "" {
		as = "GitHub as " + printable(inv.GitHubLogin)
	}
	resend := "Didn't get it, or it expired? Run: creator repo resend-invite (or ask your team leader)"
	if !inv.CanResend {
		resend = "Didn't get it? Ask your team leader to resend it from the team page"
	}
	var first string
	switch inv.Status {
	case "expired":
		first = fmt.Sprintf("Your invitation to %s on GitHub expired (they last 7 days).", links.FullName)
		resend = "Get a new one: creator repo resend-invite (or ask your team leader)"
		if !inv.CanResend {
			resend = "Ask your team leader to resend it from the team page"
		}
	case "not_invited":
		first = fmt.Sprintf("You haven't been invited to %s on GitHub yet; it happens within a few minutes.", links.FullName)
		resend = "Waited longer? Run: creator repo resend-invite (or ask your team leader)"
	case "failed", "removed_on_github":
		first = fmt.Sprintf("Your invitation to %s on GitHub was declined or withdrawn.", links.FullName)
		resend = "Get a new one: creator repo resend-invite (or ask your team leader)"
	default:
		first = fmt.Sprintf("Accept your invitation to %s on GitHub first.", links.FullName)
	}
	lines := []string{first}
	if inv.Status == "pending" {
		lines = append(lines, fmt.Sprintf("Open %s, signed in to %s, and click Accept invitation", links.InvitationURL, as))
	}
	lines = append(lines, resend, "Then run creator setup again")
	return lines
}

// --- framework.Step ---------------------------------------------------------------------------

func (s *teamRepoStep) Check(ctx context.Context) (bool, error) {
	p, _, err := s.plan(ctx)
	if err != nil {
		return false, err
	}
	s.waiting = ""
	switch {
	case p.kind == planWait && errors.Is(p.err, ErrRepoNotOffered):
		s.waiting = "skipped, this PathCreators server doesn't offer team repositories yet"
	case p.kind == planWait:
		s.waiting = "nothing to get yet, " + p.err.Error()
	}
	return p.kind == planDone || p.kind == planWait, nil
}

func (s *teamRepoStep) Preview(ctx context.Context) ([]string, error) {
	p, _, err := s.plan(ctx)
	if err != nil {
		return nil, err
	}
	return p.lines, nil
}

func (s *teamRepoStep) Apply(ctx context.Context) error {
	p, e, err := s.plan(ctx)
	if err != nil {
		return err
	}
	switch p.kind {
	case planDone, planWait:
		return nil
	case planSignIn:
		return errors.New(`this computer needs to sign in to PathCreators first: run "creator login", then run creator setup again`)
	case planStop:
		return p.err
	case planClone:
		return s.clone(ctx, e, p)
	}
	return s.sync(ctx, e, p)
}

func (s *teamRepoStep) clone(ctx context.Context, e repoEnv, p repoPlan) error {
	t := e.tools
	login := p.repo.Invite.GitHubLogin
	auth, err := signIn(ctx, t, p.auth, login)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(p.path), 0o755); err != nil {
		return fmt.Errorf("can't create %s: %w", filepath.Dir(p.path), err)
	}
	args := append(append(protoArgs(auth.url), auth.helperArgs()...), "clone", "--quiet", "--origin", "origin", "--", auth.url, p.path)
	note("Downloading %s into %s...", p.links.FullName, p.path)
	cloneCtx, cancel := context.WithTimeout(ctx, 30*time.Minute)
	defer cancel()
	if auth.kind == authGCM {
		err = t.interactive(cloneCtx, "", "git", args...)
	} else {
		var out string
		out, err = t.git(cloneCtx, "", args...)
		if err != nil {
			err = gitProblem(out, err)
		}
	}
	if err != nil {
		return fmt.Errorf("git couldn't download your team's repository: %v. Nothing was left behind; run creator setup again to retry", err)
	}
	if auth.helper != "" {
		if err := saveHelper(ctx, t, p.path, auth.helper); err != nil {
			return err
		}
	}
	note("Your team's code is in %s. Open that folder to start: it's a normal git repository, so commit and push as you.", p.path)
	return saveRecord(e.creatorDir, repoStepID, repoRecord{Path: p.path, FullName: p.links.FullName, Origin: auth.url, ClonedBySetup: true, Helper: auth.helper, Chosen: p.where == "override"})
}

// saveHelper makes this clone (only) sign in through helper: its own git settings reset the
// list of helpers and add this one. The builder's global git settings are left alone.
func saveHelper(ctx context.Context, t repoTools, dir, helper string) error {
	if out, err := t.git(ctx, dir, "config", "--local", "--replace-all", "credential.helper", ""); err != nil {
		return fmt.Errorf("couldn't save how git signs in for %s: %v", dir, gitProblem(out, err))
	}
	if out, err := t.git(ctx, dir, "config", "--local", "--add", "credential.helper", helper); err != nil {
		return fmt.Errorf("couldn't save how git signs in for %s: %v", dir, gitProblem(out, err))
	}
	return nil
}

func (s *teamRepoStep) sync(ctx context.Context, e repoEnv, p repoPlan) error {
	t := e.tools
	rec := repoRecord{Path: p.path, FullName: p.links.FullName, Origin: p.origin, Chosen: p.where == "override"}
	if p.rec != nil && sameFolder(p.rec.Path, p.path) {
		rec.ClonedBySetup, rec.Helper = p.rec.ClonedBySetup, p.rec.Helper
		rec.Chosen = rec.Chosen || p.rec.Chosen
	}
	if p.needAuth {
		auth, err := signIn(ctx, t, p.auth, p.repo.Invite.GitHubLogin)
		if err != nil {
			return err
		}
		if auth.url != p.origin {
			// The other form of the same repository works (SSH instead of HTTPS, or back).
			if out, err := t.git(ctx, p.path, "remote", "set-url", "--", "origin", auth.url); err != nil {
				return fmt.Errorf("couldn't point %s at %s: %v", p.path, auth.url, gitProblem(out, err))
			}
			note("%s now reaches GitHub at %s (it was %s).", p.path, auth.url, redact(p.origin))
			rec.Origin = auth.url
		}
		if auth.helper != "" {
			if err := saveHelper(ctx, t, p.path, auth.helper); err != nil {
				return err
			}
			rec.Helper = auth.helper
		}
		if auth.kind == authGCM {
			if err := t.interactive(ctx, p.path, "git", append(protoArgs(rec.Origin), "fetch", "--quiet", "--", "origin")...); err != nil {
				return fmt.Errorf("git still can't reach your team's repository: %v", err)
			}
		}
		// Now that git gets in, see whether it can be brought up to date too.
		again := s.planSync(ctx, e, repoPlan{kind: planSync, repo: p.repo, links: p.links, path: p.path, where: p.where, rec: &rec})
		if again.needAuth {
			return fmt.Errorf("git still can't reach your team's repository from %s. %s", p.path, noAuthHelp(again.auth, p.repo.Invite.GitHubLogin))
		}
		p.needFF, p.branch = again.needFF, again.branch
	}
	if p.needFF {
		fetchCtx, cancel := context.WithTimeout(ctx, 15*time.Minute)
		defer cancel()
		if out, err := t.git(fetchCtx, p.path, append(protoArgs(rec.Origin), "fetch", "--quiet", "--", "origin")...); err != nil {
			return fmt.Errorf("git couldn't fetch the latest changes into %s: %v", p.path, gitProblem(out, err))
		}
		if out, err := t.git(ctx, p.path, "merge", "--ff-only", "--quiet", "--", "refs/remotes/origin/"+p.branch); err != nil {
			note("%s couldn't be brought up to date by fast-forward, so setup left it as it is (%v). Pull when you're ready: git pull", p.path, gitProblem(out, err))
		} else {
			note("Brought %s up to date with %s on GitHub.", p.path, p.branch)
		}
	}
	return saveRecord(e.creatorDir, repoStepID, rec)
}

// HasRecord: setup remembers a clone (it made it, or found it).
func (s *teamRepoStep) HasRecord(context.Context) (bool, error) {
	e, err := s.environment()
	if err != nil {
		return false, err
	}
	var rec repoRecord
	return loadRecord(e.creatorDir, repoStepID, &rec)
}

// Undo forgets the clone. It never deletes it: the folder is the team's work.
func (s *teamRepoStep) Undo(context.Context) error {
	e, err := s.environment()
	if err != nil {
		return err
	}
	var rec repoRecord
	found, err := loadRecord(e.creatorDir, repoStepID, &rec)
	if err != nil || !found {
		return err
	}
	if rec.Path != "" {
		note("Your team's repository stays in %s: setup never deletes your code.", rec.Path)
	}
	return saveRecord(e.creatorDir, repoStepID, nil)
}

// Remove (framework.Remover) takes nothing away: "creator uninstall" never touches
// repositories. Being a Remover tells uninstall that a damaged record here is nothing to stop
// for.
func (s *teamRepoStep) Remove(context.Context, framework.RemoveOptions) ([]string, error) {
	return nil, nil
}
