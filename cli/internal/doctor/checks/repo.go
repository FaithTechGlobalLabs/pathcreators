package checks

// The team repository (INS-10): the builder's GitHub invitation is accepted, git reaches the
// repository signed in as them, the clone's origin is the team repository, and the default
// branch is there. The four lines share one look (steps.InspectTeamRepo), made once per
// "creator doctor" run.

import (
	"context"
	"fmt"
	"strings"
	"sync"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
)

func init() {
	look := onceFor(10*time.Second, steps.InspectTeamRepo)
	framework.Register(repoInviteCheck{inspect: look})
	framework.Register(repoAccessCheck{inspect: look})
	framework.Register(repoCloneCheck{inspect: look})
	framework.Register(repoBranchCheck{inspect: look})
}

type inspectFunc func(ctx context.Context) steps.RepoReport

// onceFor shares one look between the checks of a run (it is reused for ttl).
func onceFor(ttl time.Duration, inspect inspectFunc) inspectFunc {
	var mu sync.Mutex
	var at time.Time
	var last steps.RepoReport
	return func(ctx context.Context) steps.RepoReport {
		mu.Lock()
		defer mu.Unlock()
		if at.IsZero() || time.Since(at) > ttl {
			last, at = inspect(ctx), time.Now()
		}
		return last
	}
}

// common answers the cases all four checks share: no sign-in, no repository feature, the
// server unreachable, no repository yet. ok is false when the check should go on.
func common(r steps.RepoReport, first bool) (framework.Result, bool) {
	switch {
	case r.NotSignedIn():
		return framework.Result{Status: framework.Skip, Message: "Not checked: this computer isn't signed in (see the sign-in line)."}, true
	case r.NotOffered():
		return framework.Result{Status: framework.Skip, Message: "This PathCreators server doesn't offer team repositories to Creator yet."}, true
	case r.Err != nil && first:
		return framework.Result{Status: framework.Warn, Message: fmt.Sprintf("PathCreators couldn't say where your team's repository is: %s", plain(r.Err.Error())), Fix: "Check your internet connection, then run creator doctor again."}, true
	case r.Err != nil:
		return framework.Result{Status: framework.Skip, Message: "Not checked: see the GitHub invitation line."}, true
	case r.Repo.Repository == nil && first:
		return framework.Result{Status: framework.Warn, Message: "Your team has no repository on GitHub yet.", Fix: capitalise(plain(r.WaitingReason())) + "."}, true
	case r.Repo.Repository == nil:
		return framework.Result{Status: framework.Skip, Message: "Not checked: your team has no repository yet."}, true
	}
	return framework.Result{}, false
}

// --- invitation ---------------------------------------------------------------------------

type repoInviteCheck struct{ inspect inspectFunc }

func (repoInviteCheck) ID() string    { return "github-invite" }
func (repoInviteCheck) Title() string { return "GitHub invitation" }
func (repoInviteCheck) Order() int    { return 60 }

func (c repoInviteCheck) Run(ctx context.Context) framework.Result {
	r := c.inspect(ctx)
	if res, done := common(r, true); done {
		return res
	}
	repo, inv := r.Repo.Repository, r.Repo.Invite
	switch {
	case inv.Accepted():
		who := plain(inv.AcceptedLogin)
		if who == "" {
			who = plain(inv.GitHubLogin)
		}
		return framework.Result{Status: framework.OK, Message: fmt.Sprintf("Accepted: %s is in %s.", nonEmpty(who, "your GitHub account"), plain(repo.FullName))}
	case r.Access == nil && !r.Unreachable:
		// GitHub lets them in; PathCreators hears about the acceptance shortly.
		return framework.Result{Status: framework.OK, Message: fmt.Sprintf("Accepted on GitHub: git can open %s as you (PathCreators shows it shortly).", plain(repo.FullName))}
	}
	help := r.InviteHelp()
	return framework.Result{Status: framework.Fail, Message: plain(help[0]), Fix: plain(strings.Join(help[1:], ". ")) + "."}
}

// --- access ------------------------------------------------------------------------------------

type repoAccessCheck struct{ inspect inspectFunc }

func (repoAccessCheck) ID() string    { return "repo-access" }
func (repoAccessCheck) Title() string { return "Team repository access" }
func (repoAccessCheck) Order() int    { return 61 }

func (c repoAccessCheck) Run(ctx context.Context) framework.Result {
	r := c.inspect(ctx)
	if res, done := common(r, false); done {
		return res
	}
	name := plain(r.Repo.Repository.FullName)
	switch {
	case r.Access == nil:
		return framework.Result{Status: framework.OK, Message: fmt.Sprintf("git reaches %s on GitHub, signed in as you.", name)}
	case r.Unreachable:
		return framework.Result{Status: framework.Warn, Message: "GitHub unreachable from this computer right now, so git couldn't be checked.", Fix: "Check your internet connection and try later (creator doctor). Nothing on this computer was changed."}
	case !r.Repo.Invite.Accepted():
		return framework.Result{Status: framework.Skip, Message: "Not checked: accept your GitHub invitation first (see the line above)."}
	}
	return framework.Result{
		Status:  framework.Fail,
		Message: fmt.Sprintf("git can't reach %s: %s.", name, plain(r.Access.Error())),
		Fix:     "Run \"creator setup\": it signs git in to GitHub as you (with your browser if needed). Use the GitHub account " + nonEmpty(plain(r.Repo.Invite.GitHubLogin), "your invitation is for") + ".",
	}
}

// --- the clone -------------------------------------------------------------------------------

type repoCloneCheck struct{ inspect inspectFunc }

func (repoCloneCheck) ID() string    { return "repo-clone" }
func (repoCloneCheck) Title() string { return "Team repository on this computer" }
func (repoCloneCheck) Order() int    { return 62 }

func (c repoCloneCheck) Run(ctx context.Context) framework.Result {
	r := c.inspect(ctx)
	if res, done := common(r, false); done {
		return res
	}
	folder, name := plain(r.Folder), plain(r.Repo.Repository.FullName)
	switch {
	case r.OriginMatches:
		return framework.Result{Status: framework.OK, Message: fmt.Sprintf("%s, and its origin is %s.", folder, name)}
	case r.Cloned:
		origin := plain(steps.RedactURL(r.Origin))
		if origin == "" {
			origin = "no origin"
		}
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("%s is a git repository, but its origin is %s, not your team's %s.", folder, origin, name),
			Fix:     "Choose another folder for your team's repository (creator repo folder <folder>), then run \"creator setup\".",
		}
	case r.Exists:
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("%s exists but isn't a git repository, so your team's repository can't go there.", folder),
			Fix:     "Move it, or choose another folder (creator repo folder <folder>), then run \"creator setup\".",
		}
	}
	return framework.Result{
		Status:  framework.Warn,
		Message: fmt.Sprintf("Your team's repository isn't on this computer yet (it goes in %s).", folder),
		Fix:     "Run \"creator setup\" to download it.",
	}
}

// --- the default branch -------------------------------------------------------------------------

type repoBranchCheck struct{ inspect inspectFunc }

func (repoBranchCheck) ID() string    { return "repo-branch" }
func (repoBranchCheck) Title() string { return "Default branch" }
func (repoBranchCheck) Order() int    { return 63 }

func (c repoBranchCheck) Run(ctx context.Context) framework.Result {
	r := c.inspect(ctx)
	if res, done := common(r, false); done {
		return res
	}
	switch {
	case !r.OriginMatches:
		return framework.Result{Status: framework.Skip, Message: "Not checked: your team's repository isn't on this computer (see the line above)."}
	case r.DefaultBranch == "":
		return framework.Result{Status: framework.Warn, Message: "Creator couldn't find out your team's default branch.", Fix: "Check your internet connection, then run creator doctor again."}
	case r.BranchPresent:
		return framework.Result{Status: framework.OK, Message: fmt.Sprintf("%s is there.", plain(r.DefaultBranch))}
	}
	b := plain(r.DefaultBranch)
	return framework.Result{
		Status:  framework.Fail,
		Message: fmt.Sprintf("Your clone doesn't have the team's default branch %s.", b),
		Fix:     fmt.Sprintf("In %s run: git fetch origin && git switch %s", r.Folder, b),
	}
}

func nonEmpty(s, fallback string) string {
	if s == "" {
		return fallback
	}
	return s
}

func capitalise(s string) string {
	if s == "" {
		return s
	}
	return strings.ToUpper(s[:1]) + s[1:]
}
