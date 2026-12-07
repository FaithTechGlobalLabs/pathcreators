package cmd

import (
	"context"
	"errors"
	"fmt"
	"net/http"
	"os"
	"os/exec"
	"regexp"
	"strings"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/deploys"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/spf13/cobra"
)

func init() { register(newDeployStatusCmd) }

// Tests replace these.
var (
	deploySleep = func(ctx context.Context, d time.Duration) error {
		t := time.NewTimer(d)
		defer t.Stop()
		select {
		case <-ctx.Done():
			return ctx.Err()
		case <-t.C:
			return nil
		}
	}
	gitOutput = func(ctx context.Context, args ...string) (string, error) {
		return runGit(ctx, 5*time.Second, args...)
	}
	// gitFetchMain brings origin/main up to date, so a teammate's newer commit can be checked
	// for the one being followed. Bounded, never prompting for a password.
	gitFetchMain = func(ctx context.Context) error {
		_, err := runGit(ctx, 20*time.Second, "fetch", "--quiet", "origin", "main")
		return err
	}
)

func runGit(ctx context.Context, limit time.Duration, args ...string) (string, error) {
	ctx, cancel := context.WithTimeout(ctx, limit)
	defer cancel()
	cmd := exec.CommandContext(ctx, "git", args...)
	cmd.Env = append(os.Environ(), "GIT_TERMINAL_PROMPT=0")
	out, err := cmd.Output()
	return strings.TrimSpace(string(out)), err
}

// Exit codes of deploy-status besides 0 (live). exitCouldNotCheck is never "it failed": Claude
// says it couldn't check (ship.md).
const (
	exitNotLive       = 1
	exitStillGoing    = 2
	exitCouldNotCheck = 3
)

var commitShape = regexp.MustCompile(`^[0-9a-fA-F]{7,40}$`)

// newDeployStatusCmd is how the FaithTech skill follows a change it pushed (E10.S4, CRT-04:
// putting a change live is a plain request, not a /ship command): it reads the team's deploys
// from PathCreators (GET /api/creator/deploys) and, with --wait, follows the deploy of the
// pushed commit until it is live, or explains why it isn't.
func newDeployStatusCmd() *cobra.Command {
	var asJSON, wait bool
	var commit string
	var timeout, every time.Duration
	cmd := &cobra.Command{
		Use:   "deploy-status",
		Short: "Show whether your latest change is live, or follow it until it is",
		Long: `Show your app's address and whether your latest change is live.

Every push to main puts your app live within a few minutes. With --wait, Creator
follows the deploy of the commit you just pushed (this folder's HEAD, or
--commit) until it is live, or tells you why it isn't and what is live instead:

  git push origin main
  creator deploy-status --wait

Exit status: 0 live (or, without --wait, answered), 1 didn't go live, 2 still
going when the time ran out, 3 couldn't check (PathCreators unreachable for the
whole --timeout, not signed in, or not in the repository): that says nothing
about the deploy.`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			ctx, out, errOut := cmd.Context(), cmd.OutOrStdout(), cmd.ErrOrStderr()
			client, err := deployClient()
			if err != nil {
				fmt.Fprintln(errOut, err)
				return exitError{code: exitCouldNotCheck}
			}
			if !wait {
				team, raw, err := client.Fetch(ctx)
				if err != nil {
					fmt.Fprintf(errOut, "Couldn't get your team's deploys: %v\n", err)
					return exitError{code: exitCouldNotCheck}
				}
				if asJSON {
					_, err := out.Write(append(raw, '\n'))
					return err
				}
				fmt.Fprintln(out, deploys.Summary(team, nowFunc()))
				return nil
			}
			if commit == "" {
				head, err := gitOutput(ctx, "rev-parse", "HEAD")
				if err != nil || !commitShape.MatchString(head) {
					fmt.Fprintln(errOut, "Run this in your team's repository after pushing, or name the commit: creator deploy-status --wait --commit <sha>")
					return exitError{code: exitCouldNotCheck}
				}
				commit = head
			}
			if !commitShape.MatchString(commit) {
				fmt.Fprintf(errOut, "%q isn't a commit id (7 to 40 letters 0-9 and a-f).\n", commit)
				return exitError{code: exitCouldNotCheck}
			}
			follow := &deploys.Follow{
				Client:         client,
				Commit:         strings.ToLower(commit),
				Every:          max(every, 2*time.Second),
				Timeout:        timeout,
				Out:            out,
				Now:            nowFunc,
				Sleep:          deploySleep,
				Contains:       containsCommit,
				Known:          knownCommit,
				Fetch:          gitFetchMain,
				NotStartedHint: 3 * time.Minute,
			}
			outcome, _, _ := follow.Run(ctx) // it prints why, also when it couldn't check
			refreshSessionStatus(ctx)        // the status line shows the result at its next refresh
			switch outcome {
			case deploys.Live:
				return nil
			case deploys.NotLive:
				return exitError{code: exitNotLive}
			case deploys.TimedOut:
				return exitError{code: exitStillGoing}
			default:
				return exitError{code: exitCouldNotCheck}
			}
		},
	}
	cmd.Flags().BoolVar(&asJSON, "json", false, "print PathCreators' answer as JSON, for other programs to read")
	cmd.Flags().BoolVar(&wait, "wait", false, "follow the deploy of the pushed commit until it is live or failed")
	cmd.Flags().StringVar(&commit, "commit", "", "the commit to follow with --wait (default: HEAD of this folder)")
	cmd.Flags().DurationVar(&timeout, "timeout", 10*time.Minute, "how long --wait follows the deploy")
	cmd.Flags().DurationVar(&every, "every", 10*time.Second, "how often --wait asks PathCreators")
	_ = cmd.Flags().MarkHidden("every")
	return cmd
}

// deployClient is a client for the signed-in builder.
func deployClient() (*deploys.Client, error) {
	acct, err := openAccount("")
	if err != nil {
		return nil, err
	}
	cred, _, err := acct.vault.Load(acct.server)
	if errors.Is(err, keychain.ErrNotFound) {
		return nil, fmt.Errorf("this computer isn't signed in to PathCreators (%s). Run: creator login", acct.server)
	}
	if err != nil {
		return nil, err
	}
	if cred.Expired(nowFunc()) {
		return nil, errors.New("your sign-in has ended. Run: creator login")
	}
	return &deploys.Client{
		HTTP: &http.Client{
			Timeout:       15 * time.Second,
			CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
		},
		Server:    acct.server,
		Token:     cred.Token,
		UserAgent: userAgent(),
	}, nil
}

// containsCommit reports whether newer includes commit, in this folder's repository. A
// commit this computer hasn't fetched counts as not including it.
func containsCommit(ctx context.Context, newer, commit string) bool {
	if !commitShape.MatchString(newer) || !commitShape.MatchString(commit) {
		return false
	}
	_, err := gitOutput(ctx, "merge-base", "--is-ancestor", commit, newer)
	return err == nil
}

// knownCommit reports whether this folder's repository has sha.
func knownCommit(ctx context.Context, sha string) bool {
	if !commitShape.MatchString(sha) {
		return false
	}
	_, err := gitOutput(ctx, "cat-file", "-e", sha+"^{commit}")
	return err == nil
}

// refreshSessionStatus asks for the session status again now (one request), so the status
// line and /team-status show the deploy that just finished. If that fails, the last good
// status stays, marked as old.
func refreshSessionStatus(ctx context.Context) {
	env, err := newLaunchEnv(4 * time.Second)
	if err != nil || env.Cache.Fetch == nil {
		return
	}
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	env.Cache.Refresh(ctx)
}
