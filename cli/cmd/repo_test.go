package cmd

import (
	"context"
	"errors"
	"path/filepath"
	"strings"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
)

func fakeRepoCalls(t *testing.T, report steps.RepoReport, resend func() (steps.TeamRepo, error)) {
	t.Helper()
	savedInspect, savedResend := inspectTeamRepo, resendRepoInvite
	t.Cleanup(func() { inspectTeamRepo, resendRepoInvite = savedInspect, savedResend })
	inspectTeamRepo = func(context.Context) steps.RepoReport { return report }
	resendRepoInvite = func(context.Context) (steps.TeamRepo, error) { return resend() }
}

func pendingRepo() steps.TeamRepo {
	return steps.TeamRepo{
		Stage: "ready",
		Repository: &steps.RepoLinks{Name: "team-x", FullName: "faithtech-builds/team-x", URL: "https://github.com/faithtech-builds/team-x",
			CloneURL: "https://github.com/faithtech-builds/team-x.git", InvitationURL: "https://github.com/faithtech-builds/team-x/invitations"},
		Invite: steps.RepoInvite{Status: "pending", GitHubLogin: "daniel-pcdemo-x9", CanResend: true},
	}
}

func TestRepoCommandShowsTheInvitationAndFolder(t *testing.T) {
	fakeRepoCalls(t, steps.RepoReport{Repo: pendingRepo(), Folder: "/home/d/PathCreators/team-x", Where: "default", Access: errors.New("denied")}, nil)
	code, out, _ := execute(t, "repo")
	if code != 0 {
		t.Fatalf("exit %d", code)
	}
	for _, want := range []string{"faithtech-builds/team-x", "pending (for daniel-pcdemo-x9)", "/home/d/PathCreators/team-x (the default; not downloaded yet)", "team-x/invitations", "creator repo resend-invite"} {
		if !strings.Contains(out, want) {
			t.Errorf("output lacks %q:\n%s", want, out)
		}
	}
	fakeRepoCalls(t, steps.RepoReport{Err: steps.ErrNotSignedIn}, nil)
	if code, _, errOut := execute(t, "repo"); code != 1 || !strings.Contains(errOut, "creator login") {
		t.Fatalf("signed out: %d %s", code, errOut)
	}
}

func TestRepoResendInvite(t *testing.T) {
	fakeRepoCalls(t, steps.RepoReport{}, func() (steps.TeamRepo, error) { return pendingRepo(), nil })
	code, out, _ := execute(t, "repo", "resend-invite")
	if code != 0 || !strings.Contains(out, "new invitation to daniel-pcdemo-x9") || !strings.Contains(out, "team-x/invitations") {
		t.Fatalf("resend: %d %s", code, out)
	}
	fakeRepoCalls(t, steps.RepoReport{}, func() (steps.TeamRepo, error) {
		return steps.TeamRepo{}, &steps.RepoAPIError{Status: 429, Code: "resend_limit", Message: "You can resend an invitation 3 times a day. Try again tomorrow."}
	})
	if code, _, errOut := execute(t, "repo", "resend-invite"); code != 1 || !strings.Contains(errOut, "3 times a day") {
		t.Fatalf("limit: %d %s", code, errOut)
	}
}

func TestRepoFolderCommand(t *testing.T) {
	code, out, _ := execute(t, "repo", "folder")
	if code != 0 || !strings.Contains(out, "(the default)") {
		t.Fatalf("default: %d %s", code, out)
	}
	tmp := t.TempDir()
	t.Setenv("HOME", tmp)
	t.Setenv("XDG_CONFIG_HOME", tmp)
	cmd := newRootCmd()
	var buf strings.Builder
	if code := run(context.Background(), cmd, []string{"repo", "folder", filepath.Join(tmp, "code", "app")}, &buf, &buf); code != 0 {
		t.Fatalf("set: %s", buf.String())
	}
	if got, _ := steps.RepoFolderOverride(); got != filepath.Join(tmp, "code", "app") {
		t.Fatalf("saved %q", got)
	}
}
