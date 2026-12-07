package checks

import (
	"context"
	"encoding/json"
	"errors"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
)

func repoChecks(r steps.RepoReport) []framework.Check {
	look := func(context.Context) steps.RepoReport { return r }
	return []framework.Check{repoInviteCheck{look}, repoAccessCheck{look}, repoCloneCheck{look}, repoBranchCheck{look}}
}

func statuses(t *testing.T, r steps.RepoReport) (map[string]framework.Result, string) {
	t.Helper()
	rep := framework.RunAll(context.Background(), repoChecks(r))
	out := map[string]framework.Result{}
	var text []string
	for _, c := range rep.Checks {
		out[c.ID] = c.Result
		text = append(text, c.Status.String()+" "+c.Message+" | "+c.Fix)
	}
	return out, strings.Join(text, "\n")
}

func want(t *testing.T, got map[string]framework.Result, text string, expect map[string]framework.Status) {
	t.Helper()
	for id, s := range expect {
		if got[id].Status != s {
			t.Errorf("%s: %s, want %s\n%s", id, got[id].Status, s, text)
		}
	}
}

func ready(status string) steps.TeamRepo {
	return steps.TeamRepo{
		Stage: "ready",
		Repository: &steps.RepoLinks{
			Name: "team-x", FullName: "faithtech-builds/team-x",
			URL: "https://github.com/faithtech-builds/team-x", CloneURL: "https://github.com/faithtech-builds/team-x.git",
			InvitationURL: "https://github.com/faithtech-builds/team-x/invitations",
		},
		Invite: steps.RepoInvite{Status: status, GitHubLogin: "daniel-pcdemo-x9", CanResend: true},
	}
}

func TestRepoChecks(t *testing.T) {
	const (
		ok   = framework.OK
		warn = framework.Warn
		fail = framework.Fail
		skip = framework.Skip
	)
	denied := errors.New("GitHub didn't let git in as you (remote: Repository not found.)")

	// Green: accepted, reachable, cloned with the right origin, main is there.
	got, text := statuses(t, steps.RepoReport{Repo: ready("accepted"), Folder: "/home/d/PathCreators/team-x", Cloned: true, Exists: true,
		Origin: "https://github.com/faithtech-builds/team-x.git", OriginMatches: true, DefaultBranch: "main", BranchPresent: true})
	want(t, got, text, map[string]framework.Status{"github-invite": ok, "repo-access": ok, "repo-clone": ok, "repo-branch": ok})

	// Pending: the invitation line fails with the link and the resend offer.
	got, text = statuses(t, steps.RepoReport{Repo: ready("pending"), Folder: "/f", Access: denied})
	want(t, got, text, map[string]framework.Status{"github-invite": fail, "repo-access": skip, "repo-clone": warn, "repo-branch": skip})
	inv := got["github-invite"]
	if !strings.Contains(inv.Message, "Accept your invitation") || !strings.Contains(inv.Fix, "/invitations") || !strings.Contains(inv.Fix, "creator repo resend-invite") {
		t.Errorf("pending: %+v", inv)
	}
	// Accepted on GitHub before PathCreators heard: OK.
	got, text = statuses(t, steps.RepoReport{Repo: ready("pending"), Folder: "/f"})
	want(t, got, text, map[string]framework.Status{"github-invite": ok, "repo-access": ok})

	// Accepted, but git can't sign in: access fails with what to do.
	got, text = statuses(t, steps.RepoReport{Repo: ready("accepted"), Folder: "/f", Access: denied})
	want(t, got, text, map[string]framework.Status{"github-invite": ok, "repo-access": fail})
	if !strings.Contains(got["repo-access"].Fix, "creator setup") || !strings.Contains(got["repo-access"].Fix, "daniel-pcdemo-x9") {
		t.Errorf("access fix: %+v", got["repo-access"])
	}

	// The folder holds another repository.
	got, text = statuses(t, steps.RepoReport{Repo: ready("accepted"), Folder: "/f", Exists: true, Cloned: true, Origin: "https://github.com/someone-pcdemo-x9/else.git"})
	want(t, got, text, map[string]framework.Status{"repo-clone": fail, "repo-branch": skip})
	if !strings.Contains(got["repo-clone"].Message, "someone-pcdemo-x9/else") {
		t.Errorf("clone: %+v", got["repo-clone"])
	}
	// The default branch is missing from the clone.
	got, text = statuses(t, steps.RepoReport{Repo: ready("accepted"), Folder: "/f", Exists: true, Cloned: true, OriginMatches: true, DefaultBranch: "main"})
	want(t, got, text, map[string]framework.Status{"repo-branch": fail})
	if !strings.Contains(got["repo-branch"].Fix, "git switch main") {
		t.Errorf("branch: %+v", got["repo-branch"])
	}

	// No repository yet: one warning saying who creates it, the rest skipped.
	got, text = statuses(t, steps.RepoReport{Repo: steps.TeamRepo{Stage: "can_create"}})
	want(t, got, text, map[string]framework.Status{"github-invite": warn, "repo-access": skip, "repo-clone": skip, "repo-branch": skip})
	if !strings.Contains(got["github-invite"].Fix, "team leader") {
		t.Errorf("no repo: %+v", got["github-invite"])
	}
	// Not signed in, or a server without the feature: all skipped.
	for _, err := range []error{steps.ErrNotSignedIn, steps.ErrRepoNotOffered} {
		got, text = statuses(t, steps.RepoReport{Err: err})
		want(t, got, text, map[string]framework.Status{"github-invite": skip, "repo-access": skip, "repo-clone": skip, "repo-branch": skip})
	}
	// PathCreators unreachable: one warning.
	got, text = statuses(t, steps.RepoReport{Err: errors.New("couldn't reach PathCreators")})
	want(t, got, text, map[string]framework.Status{"github-invite": warn, "repo-access": skip})
}

func TestRepoChecksShareOneLook(t *testing.T) {
	calls := 0
	look := onceFor(1<<62, func(context.Context) steps.RepoReport { calls++; return steps.RepoReport{Err: steps.ErrNotSignedIn} })
	framework.RunAll(context.Background(), []framework.Check{repoInviteCheck{look}, repoAccessCheck{look}, repoCloneCheck{look}, repoBranchCheck{look}})
	if calls != 1 {
		t.Fatalf("looked %d times, want once per run", calls)
	}
}

// A token in the clone's origin never reaches the doctor report (screen or --json).
func TestRepoChecksRedactTheOrigin(t *testing.T) {
	r := steps.RepoReport{Repo: ready("accepted"), Folder: "/f", Exists: true, Cloned: true,
		Origin: "https://user:ghp_x@github.com/someone-pcdemo-x9/else.git"}
	rep := framework.RunAll(context.Background(), repoChecks(r))
	data, err := json.Marshal(rep)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(data), "ghp_x") || strings.Contains(string(data), "user:") {
		t.Fatalf("the origin's credentials leaked: %s", data)
	}
	if !strings.Contains(string(data), "https://github.com/someone-pcdemo-x9/else.git") {
		t.Fatalf("the origin should still be named: %s", data)
	}
}

func TestRepoAccessWhenGitHubIsUnreachable(t *testing.T) {
	got, text := statuses(t, steps.RepoReport{Repo: ready("accepted"), Folder: "/f", Exists: true, Cloned: true, OriginMatches: true,
		Access: errors.New("GitHub can't be reached"), Unreachable: true, DefaultBranch: "main", BranchPresent: true})
	want(t, got, text, map[string]framework.Status{"github-invite": framework.OK, "repo-access": framework.Warn, "repo-clone": framework.OK, "repo-branch": framework.OK})
	if !strings.Contains(got["repo-access"].Message, "GitHub unreachable") || !strings.Contains(got["repo-access"].Fix, "try later") {
		t.Errorf("unreachable: %+v", got["repo-access"])
	}
}
