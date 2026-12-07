package steps

// What PathCreators says about the builder's team repository (GET /api/creator/repository)
// and the "send me a new invitation" call (POST /api/creator/repository/resend), both with
// the builder token. Shared by the repository step (repo.go), "creator doctor" and
// "creator repo". GitHub credentials never pass through here: PathCreators only says where
// the repository is and whether the builder's invitation was accepted.

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"runtime"
	"strings"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/signin"
)

// TeamRepo is the builder's team repository and their own GitHub invitation.
type TeamRepo struct {
	TeamID string `json:"team_id"`
	// Stage is where the repository stands: not_approved, waiting_for_environment,
	// can_create, creating, ready or failed.
	Stage      string     `json:"stage"`
	Repository *RepoLinks `json:"repository"`
	Invite     RepoInvite `json:"invite"`
}

// RepoLinks are the repository's addresses on GitHub, once it exists.
type RepoLinks struct {
	Name          string `json:"name"`
	FullName      string `json:"full_name"`
	URL           string `json:"url"`
	CloneURL      string `json:"clone_url"`
	InvitationURL string `json:"invitation_url"`
}

// RepoInvite is the builder's invitation: pending, accepted, expired, not_invited, failed,
// removed_on_github, removing, account_gone, no_username or username_unconfirmed.
type RepoInvite struct {
	Status        string `json:"status"`
	GitHubLogin   string `json:"github_login"`
	AcceptedLogin string `json:"accepted_login"`
	CanResend     bool   `json:"can_resend"`
	ResendsPerDay int    `json:"resends_per_day"`
}

// Accepted reports whether the builder has joined the repository on GitHub.
func (i RepoInvite) Accepted() bool { return i.Status == "accepted" }

var (
	// ErrRepoNotOffered: this PathCreators server doesn't serve team repositories to Creator.
	ErrRepoNotOffered = errors.New("this PathCreators server doesn't offer team repositories to Creator yet")
	// ErrNotSignedIn: there is no sign-in on this computer, or the server no longer accepts it.
	ErrNotSignedIn = errors.New(`this computer isn't signed in to PathCreators (run "creator login")`)
)

// RepoAPIError is a refusal from the server, in its own plain words.
type RepoAPIError struct {
	Status  int
	Code    string
	Message string
}

func (e *RepoAPIError) Error() string { return e.Message }

// repoAPI talks to /api/creator/repository on one server.
type repoAPI struct {
	server string
	token  string // "" asks without a sign-in (only to learn whether the server offers it)
	http   *http.Client
}

func (a repoAPI) call(ctx context.Context, method, path string) (TeamRepo, error) {
	var out TeamRepo
	req, err := http.NewRequestWithContext(ctx, method, a.server+"/api/creator/repository"+path, nil)
	if err != nil {
		return out, err
	}
	req.Header.Set("Accept", "application/json")
	if a.token != "" {
		req.Header.Set("Authorization", "Bearer "+a.token)
	}
	client := a.http
	if client == nil {
		client = &http.Client{Timeout: 20 * time.Second}
	}
	// Never follow a redirect: the token is for this server only.
	c := *client
	c.CheckRedirect = func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }
	resp, err := c.Do(req)
	if err != nil {
		return out, fmt.Errorf("couldn't reach PathCreators at %s: %w", a.server, err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, 256*1024))
	if err != nil {
		return out, err
	}
	var problem struct {
		Detail json.RawMessage `json:"detail"`
	}
	var detail struct {
		Code    string `json:"code"`
		Message string `json:"message"`
	}
	structured := json.Unmarshal(body, &problem) == nil && json.Unmarshal(problem.Detail, &detail) == nil && detail.Code != ""
	switch {
	case resp.StatusCode == http.StatusOK:
		if err := json.Unmarshal(body, &out); err != nil {
			return out, fmt.Errorf("PathCreators sent an answer about your team's repository that Creator doesn't understand: %w", err)
		}
		out.clean()
		if err := checkRepoLinks(a.server, out.Repository); err != nil {
			return TeamRepo{}, err
		}
		return out, nil
	case resp.StatusCode == http.StatusUnauthorized:
		return out, ErrNotSignedIn
	case (resp.StatusCode == http.StatusNotFound || resp.StatusCode == http.StatusMethodNotAllowed) && !structured:
		return out, ErrRepoNotOffered // no such route on this server
	case structured:
		return out, &RepoAPIError{Status: resp.StatusCode, Code: detail.Code, Message: printable(detail.Message)}
	}
	return out, &RepoAPIError{Status: resp.StatusCode, Code: fmt.Sprintf("http_%d", resp.StatusCode),
		Message: fmt.Sprintf("PathCreators couldn't say where your team's repository is (HTTP %d); try again in a minute", resp.StatusCode)}
}

// repoSession is the saved sign-in for the configured server.
type repoSession struct {
	creatorDir string
	server     string
	token      string // "" when not signed in (or the sign-in ended)
}

func loadRepoSession(now time.Time) (repoSession, error) {
	dir, err := config.Dir()
	if err != nil {
		return repoSession{}, err
	}
	server, err := config.Server("", dir)
	if err != nil {
		return repoSession{}, err
	}
	s := repoSession{creatorDir: dir, server: server}
	cred, _, err := signin.Vault{Store: keychain.New(dir, runtime.GOOS)}.Load(server)
	switch {
	case errors.Is(err, keychain.ErrNotFound):
		return s, nil
	case err != nil:
		return s, nil // unreadable: the sign-in step says so and replaces it
	case !cred.Expired(now):
		s.token = cred.Token
	}
	return s, nil
}

// FetchTeamRepo asks PathCreators for the builder's team repository and invitation. It
// returns ErrNotSignedIn or ErrRepoNotOffered when those apply.
func FetchTeamRepo(ctx context.Context) (TeamRepo, error) {
	s, err := loadRepoSession(time.Now())
	if err != nil {
		return TeamRepo{}, err
	}
	if s.token == "" {
		return TeamRepo{}, ErrNotSignedIn
	}
	return repoAPI{server: s.server, token: s.token}.call(ctx, http.MethodGet, "")
}

// ResendInvite asks PathCreators to send the builder a new GitHub invitation (the old one is
// withdrawn). The answer is the repository as it stands afterwards.
func ResendInvite(ctx context.Context) (TeamRepo, error) {
	s, err := loadRepoSession(time.Now())
	if err != nil {
		return TeamRepo{}, err
	}
	if s.token == "" {
		return TeamRepo{}, ErrNotSignedIn
	}
	return repoAPI{server: s.server, token: s.token}.call(ctx, http.MethodPost, "/resend")
}

// --- what Creator accepts as the team repository --------------------------------------------
//
// The repository's address goes to git, so a hostile or broken server must not be able to
// choose it: Creator accepts only https://github.com/<owner>/<name>.git with safe names, and
// rebuilds every address itself from those names. The fake GitHub used in tests and local
// development is allowed only with an explicit override (CREATOR_GITHUB_URL) that points at
// this computer while the PathCreators server is on this computer too.

// EnvGitHubURL names the stand-in GitHub for local development and tests.
const EnvGitHubURL = "CREATOR_GITHUB_URL"

const githubURL = "https://github.com"

var safeName = regexp.MustCompile(`^[A-Za-z0-9._-]+$`)

// ErrUnsafeRepo: the server named a repository address Creator won't hand to git.
var ErrUnsafeRepo = errors.New("PathCreators named a team repository address Creator won't use")

func isSafeName(s string) bool {
	return safeName.MatchString(s) && s != "." && s != ".." && !strings.HasPrefix(s, "-")
}

// githubBase is the GitHub Creator clones from: github.com, or the local stand-in when the
// override is set and both it and the PathCreators server are on this computer.
func githubBase(server string) (string, error) {
	override := strings.TrimRight(strings.TrimSpace(os.Getenv(EnvGitHubURL)), "/")
	if override == "" {
		return githubURL, nil
	}
	o, err := url.Parse(override)
	s, err2 := url.Parse(server)
	if err != nil || err2 != nil || (o.Scheme != "http" && o.Scheme != "https") || o.Path != "" || o.User != nil ||
		!isLoopback(o.Hostname()) || !isLoopback(s.Hostname()) {
		return "", fmt.Errorf("%w: %s=%s is only for local development (an address on this computer, with a PathCreators server on this computer)", ErrUnsafeRepo, EnvGitHubURL, printable(override))
	}
	return o.Scheme + "://" + o.Host, nil
}

// checkRepoLinks accepts the repository only as <base>/<owner>/<name>.git with safe names,
// and replaces every address with one Creator builds itself.
func checkRepoLinks(server string, l *RepoLinks) error {
	if l == nil {
		return nil
	}
	base, err := githubBase(server)
	if err != nil {
		return err
	}
	owner, name, ok := strings.Cut(l.FullName, "/")
	refuse := func(why string) error {
		return fmt.Errorf("%w (%s); ask an organiser", ErrUnsafeRepo, why)
	}
	switch {
	case !ok || !isSafeName(owner) || !isSafeName(name):
		return refuse("its name isn't <owner>/<name>")
	case l.Name != name:
		return refuse("its name doesn't match")
	case l.CloneURL != base+"/"+owner+"/"+name+".git":
		return refuse(fmt.Sprintf("only %s/<owner>/<name>.git is accepted", base))
	}
	l.URL = base + "/" + owner + "/" + name
	l.CloneURL = l.URL + ".git"
	l.InvitationURL = l.URL + "/invitations"
	return nil
}

// clean passes every text the server sent through printable.
func (r *TeamRepo) clean() {
	r.TeamID, r.Stage = printable(r.TeamID), printable(r.Stage)
	r.Invite.Status = printable(r.Invite.Status)
	r.Invite.GitHubLogin = printable(r.Invite.GitHubLogin)
	r.Invite.AcceptedLogin = printable(r.Invite.AcceptedLogin)
	if l := r.Repository; l != nil {
		l.Name, l.FullName = printable(l.Name), printable(l.FullName)
	}
}

// printable drops control characters (terminal escapes) from text a server sent.
func printable(s string) string {
	return strings.Map(func(r rune) rune {
		if r < 0x20 || r == 0x7f || (r >= 0x80 && r < 0xa0) {
			return -1
		}
		return r
	}, s)
}
