package steps

// What "creator doctor" and "creator repo" read about the team repository (INS-10). Looking
// only: nothing here changes the computer, and git never prompts.

import (
	"context"
	"errors"
	"time"
)

// RepoReport is the team repository as this computer sees it.
type RepoReport struct {
	// Err is why PathCreators couldn't say (ErrNotSignedIn, ErrRepoNotOffered, a network
	// error, or a *RepoAPIError). The rest is empty when it is set.
	Err  error
	Repo TeamRepo

	// Folder is where the clone is (or would go), and Where says why: "override" (creator
	// repo folder), "record" (setup remembers it) or "default".
	Folder string
	Where  string

	Exists        bool   // something is at Folder
	Cloned        bool   // Folder is a git repository
	Origin        string // its origin remote
	OriginMatches bool   // ... and that is the team repository

	// Unreachable: Access failed because GitHub couldn't be reached (not a sign-in problem).
	Unreachable bool
	// Access is nil when git, signed in as the builder, can read the repository (from the
	// clone's origin when it matches, else the team's clone address).
	Access        error
	DefaultBranch string // GitHub's default branch (from git, or the clone's origin/HEAD offline)
	BranchPresent bool   // the clone has that branch (locally or as origin/<branch>)
}

// InspectTeamRepo reads the team repository's state: PathCreators' answer, then the clone.
func InspectTeamRepo(ctx context.Context) RepoReport {
	s := &teamRepoStep{}
	e, err := s.environment()
	if err != nil {
		return RepoReport{Err: err}
	}
	return inspectRepo(ctx, e)
}

func inspectRepo(ctx context.Context, e repoEnv) RepoReport {
	if e.token == "" {
		return RepoReport{Err: ErrNotSignedIn}
	}
	repo, err := e.api().call(ctx, "GET", "")
	if err != nil {
		return RepoReport{Err: err}
	}
	r := RepoReport{Repo: repo}
	if repo.Repository == nil {
		return r
	}
	var rec repoRecord
	found, _ := loadRecord(e.creatorDir, repoStepID, &rec)
	var recp *repoRecord
	if found {
		recp = &rec
	}
	r.Folder, r.Where, err = e.folderFor(repo.Repository, recp)
	if err != nil {
		r.Err = err
		return r
	}
	t := e.tools
	st, _ := inspectFolder(ctx, t, r.Folder)
	r.Exists, r.Cloned, r.Origin = st.exists, st.isRepo, redact(st.origin)
	r.OriginMatches = st.isRepo && sameRepo(st.origin, repo.Repository.CloneURL)

	callCtx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	if r.OriginMatches {
		r.DefaultBranch, _, r.Access = remoteHead(callCtx, t, r.Folder, "origin", st.origin)
	} else {
		r.DefaultBranch, _, r.Access = remoteHead(callCtx, t, "", repo.Repository.CloneURL, repo.Repository.CloneURL)
	}
	r.Unreachable = IsNetworkError(r.Access)
	if r.OriginMatches {
		if r.DefaultBranch == "" { // offline or no access: what the clone remembers
			if head, err := t.git(ctx, r.Folder, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"); err == nil && safeBranch(trimRemote(head)) {
				r.DefaultBranch = trimRemote(head)
			}
		}
		if r.DefaultBranch != "" {
			r.BranchPresent = t.rev(ctx, r.Folder, "refs/heads/"+r.DefaultBranch) != "" ||
				t.rev(ctx, r.Folder, "refs/remotes/origin/"+r.DefaultBranch) != ""
		}
	}
	return r
}

func trimRemote(ref string) string {
	const prefix = "origin/"
	if len(ref) > len(prefix) && ref[:len(prefix)] == prefix {
		return ref[len(prefix):]
	}
	return ref
}

// NotSignedIn reports whether r.Err means this computer isn't signed in.
func (r RepoReport) NotSignedIn() bool { return errors.Is(r.Err, ErrNotSignedIn) }

// NotOffered reports whether the server doesn't serve team repositories to Creator.
func (r RepoReport) NotOffered() bool { return errors.Is(r.Err, ErrRepoNotOffered) }

// WaitingReason says why there is no repository yet (r.Repo.Repository is nil).
func (r RepoReport) WaitingReason() string { return waitingReason(r.Repo.Stage) }

// InviteHelp is what a builder whose invitation isn't accepted should do, one line each.
func (r RepoReport) InviteHelp() []string {
	if why := cannotJoin(r.Repo); why != "" {
		return []string{why}
	}
	return inviteHelp(r.Repo)
}
