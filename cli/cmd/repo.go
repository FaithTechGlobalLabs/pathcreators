package cmd

import (
	"context"
	"errors"
	"fmt"
	"io"
	"strings"

	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
	"github.com/spf13/cobra"
)

func init() { register(newRepoCmd) }

// Tests replace these.
var (
	inspectTeamRepo  = steps.InspectTeamRepo
	resendRepoInvite = steps.ResendInvite
)

func newRepoCmd() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "repo",
		Short: "Show your team's GitHub repository, your invitation and where it is on this computer",
		Long: `Show your team's GitHub repository, your invitation and where it is on this computer.

"creator setup" gets the repository onto this computer once you have accepted
your GitHub invitation. It goes in ~/PathCreators/<repository> unless you
choose another folder:

  creator repo folder ~/code/our-app   use this folder (run setup again after)
  creator repo folder --default        go back to ~/PathCreators/<repository>
  creator repo resend-invite           ask GitHub for a new invitation (expired or lost)

Removing PathCreators never deletes your repository.`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			return printRepo(cmd.Context(), cmd.OutOrStdout(), cmd.ErrOrStderr())
		},
	}
	var useDefault bool
	folder := &cobra.Command{
		Use:   "folder [folder]",
		Short: "Show or choose the folder setup puts your team's repository in",
		Args:  cobra.MaximumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			out := cmd.OutOrStdout()
			switch {
			case useDefault && len(args) > 0:
				return errors.New("give a folder or --default, not both")
			case useDefault:
				if _, err := steps.SetRepoFolder(""); err != nil {
					return err
				}
				fmt.Fprintln(out, "Setup will put your team's repository in ~/PathCreators/<repository>.")
				return nil
			case len(args) == 0:
				chosen, err := steps.RepoFolderOverride()
				if err != nil {
					return err
				}
				if chosen == "" {
					fmt.Fprintln(out, "~/PathCreators/<repository> (the default)")
				} else {
					fmt.Fprintln(out, chosen)
				}
				return nil
			}
			chosen, err := steps.SetRepoFolder(args[0])
			if err != nil {
				return err
			}
			fmt.Fprintf(out, "Setup will put your team's repository in %s.\n", chosen)
			fmt.Fprintln(out, `If that folder already holds a clone of it, setup uses that clone. Run "creator setup" now.`)
			return nil
		},
	}
	folder.Flags().BoolVar(&useDefault, "default", false, "go back to the default folder")
	cmd.AddCommand(folder)
	cmd.AddCommand(&cobra.Command{
		Use:   "resend-invite",
		Short: "Ask GitHub for a new invitation to your team's repository",
		Args:  cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			out, errOut := cmd.OutOrStdout(), cmd.ErrOrStderr()
			repo, err := resendRepoInvite(cmd.Context())
			var apiErr *steps.RepoAPIError
			switch {
			case errors.Is(err, steps.ErrNotSignedIn):
				fmt.Fprintln(errOut, "This computer isn't signed in to PathCreators. Run: creator login")
				return exitError{code: 1}
			case errors.Is(err, steps.ErrRepoNotOffered):
				fmt.Fprintln(errOut, "This PathCreators server can't resend invitations from Creator yet. Ask your team leader to resend it from the team page.")
				return exitError{code: 1}
			case errors.As(err, &apiErr):
				fmt.Fprintf(errOut, "No new invitation was sent: %s\n", plain(apiErr.Message))
				return exitError{code: 1}
			case err != nil:
				fmt.Fprintf(errOut, "No new invitation was sent: %v\n", err)
				return exitError{code: 1}
			}
			if repo.Invite.Accepted() {
				fmt.Fprintln(out, "You're already in your team's repository on GitHub. Run \"creator setup\" to get it onto this computer.")
				return nil
			}
			fmt.Fprintf(out, "GitHub is sending a new invitation to %s.\n", plain(nonEmptyStr(repo.Invite.GitHubLogin, "your GitHub account")))
			if repo.Repository != nil {
				fmt.Fprintf(out, "Accept it at %s (or from GitHub's email), then run \"creator setup\" again.\n", plain(repo.Repository.InvitationURL))
			}
			return nil
		},
	})
	return cmd
}

func printRepo(ctx context.Context, out, errOut io.Writer) error {
	r := inspectTeamRepo(ctx)
	switch {
	case r.NotSignedIn():
		fmt.Fprintln(errOut, "This computer isn't signed in to PathCreators. Run: creator login")
		return exitError{code: 1}
	case r.NotOffered():
		fmt.Fprintln(errOut, "This PathCreators server doesn't offer team repositories to Creator yet.")
		return exitError{code: 1}
	case r.Err != nil:
		fmt.Fprintf(errOut, "Couldn't find your team's repository: %v\n", r.Err)
		return exitError{code: 1}
	case r.Repo.Repository == nil:
		fmt.Fprintf(out, "Your team has no repository yet: %s.\n", plain(r.WaitingReason()))
		return nil
	}
	repo, inv := r.Repo.Repository, r.Repo.Invite
	fmt.Fprintf(out, "Repository    %s (%s)\n", plain(repo.FullName), plain(repo.URL))
	status := plain(strings.ReplaceAll(inv.Status, "_", " "))
	if inv.GitHubLogin != "" {
		status += " (for " + plain(inv.GitHubLogin) + ")"
	}
	fmt.Fprintf(out, "Invitation    %s\n", status)
	where := map[string]string{"override": "you chose it", "record": "setup put it there", "default": "the default"}[r.Where]
	state := "not downloaded yet"
	switch {
	case r.OriginMatches:
		state = "downloaded"
	case r.Cloned:
		state = "another repository is there"
	case r.Exists:
		state = "something else is there"
	}
	fmt.Fprintf(out, "Folder        %s (%s; %s)\n", r.Folder, where, state)
	if !inv.Accepted() && r.Access != nil {
		fmt.Fprintln(out)
		for _, line := range r.InviteHelp() {
			fmt.Fprintln(out, plain(line))
		}
		return nil
	}
	if !r.OriginMatches {
		fmt.Fprintln(out, "\nRun \"creator setup\" to get it onto this computer.")
	}
	return nil
}

func nonEmptyStr(s, fallback string) string {
	if s == "" {
		return fallback
	}
	return s
}
