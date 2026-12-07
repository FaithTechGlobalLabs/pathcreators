package cmd

import (
	"context"
	"fmt"
	"io"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/launch"
	"github.com/estephanbe/pathcreators/cli/internal/release"
	"github.com/estephanbe/pathcreators/cli/internal/update"
	"github.com/estephanbe/pathcreators/cli/internal/version"
	"github.com/spf13/cobra"
)

func init() { register(newUpdateCmd) }

// newUpdater builds the updater (tests replace it).
var newUpdater = func(f *release.Fetcher) (*update.Updater, error) {
	return update.New(f, version.Get().Version)
}

func newUpdateCmd() *cobra.Command {
	var check, allowDowngrade bool
	cmd := &cobra.Command{
		Use:   "update",
		Short: "Get the latest Creator, and tonight's FaithTech plugin",
		Long: `Update Creator to the version PathCreators serves, and the FaithTech plugin
to the version your event uses.

The download is checked before anything changes: its signature must match
PathCreators' release key, and the program its checksum. Then the new program
replaces the old one in one step. Claude Code updates itself through
Anthropic's own channel; Creator doesn't touch it.

  creator update --check             only say whether there is an update
  creator update --allow-downgrade   also go back to an older version the server serves`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			out, errOut := cmd.OutOrStdout(), cmd.ErrOrStderr()
			acct, err := openAccount("")
			if err != nil {
				return err
			}
			u, err := newUpdater(release.NewFetcher(acct.server, userAgent()))
			if err != nil {
				fmt.Fprintf(errOut, "Can't update: %v\n", err)
				return exitError{code: 1}
			}
			u.AllowDowngrade = allowDowngrade
			ctx, cancel := context.WithTimeout(cmd.Context(), 5*time.Minute)
			defer cancel()
			plan, err := u.Check(ctx)
			if err != nil {
				fmt.Fprintf(errOut, "Couldn't check for a Creator update: %v\nCheck your internet connection and try again.\n", err)
				return exitError{code: 1}
			}
			switch {
			case !plan.Available:
				fmt.Fprintln(out, "This PathCreators server doesn't offer Creator updates yet. Your Creator keeps working.")
			case plan.UpToDate():
				fmt.Fprintf(out, "✓ Creator is up to date (%s).\n", plan.Current)
			case plan.Unversioned():
				fmt.Fprintf(errOut, "! PathCreators serves Creator %q, which isn't a release number, so it can't be checked against yours (%s). Nothing was changed; ask an organiser.\n", plan.Version, plan.Current)
				if !check {
					return exitError{code: 1}
				}
			case plan.Downgrade() && !allowDowngrade:
				fmt.Fprintf(errOut, "! PathCreators serves Creator %s, which is older than yours (%s). Nothing was changed.\n  To go back anyway:\n  › creator update --allow-downgrade\n", plan.Version, plan.Current)
				if !check {
					return exitError{code: 1}
				}
			case check:
				fmt.Fprintf(out, "! Creator %s is available (you have %s).\n  › creator update\n", plan.Version, plan.Current)
			default:
				fmt.Fprintf(out, "Updating Creator from %s to %s …\n", plan.Current, plan.Version)
				if err := u.Apply(ctx, plan); err != nil {
					fmt.Fprintf(errOut, "✕ Creator wasn't updated: %v\n", err)
					return exitError{code: 1}
				}
				fmt.Fprintf(out, "✓ Updated Creator to %s.\n", plan.Version)
			}
			if check {
				return nil
			}
			return syncPlugin(cmd, out)
		},
	}
	cmd.Flags().BoolVar(&check, "check", false, "only say whether there is an update")
	cmd.Flags().BoolVar(&allowDowngrade, "allow-downgrade", false, "install the served version even if it is older than this one")
	return cmd
}

// syncPlugin brings the FaithTech plugin to the event's pinned version (CRT-06).
func syncPlugin(cmd *cobra.Command, out io.Writer) error {
	env, err := newLaunchEnv(5 * time.Second)
	if err != nil || env.Cache.Fetch == nil {
		return nil // not signed in: the plugin follows the event once you are
	}
	env.Cache.Forget()
	res := env.Cache.Get(cmd.Context())
	if res.Status == nil || res.Status.Plugin == nil {
		return nil
	}
	want := res.Status.Plugin.Version
	have, _ := launch.InstalledPluginVersion(launch.PluginDir(env.CreatorDir))
	switch {
	case have == want:
		fmt.Fprintf(out, "✓ FaithTech plugin v%s (tonight's version).\n", have)
		return nil
	case !launch.WantsPlugin(have, *res.Status.Plugin):
		fmt.Fprintf(out, "✓ FaithTech plugin v%s (newer than tonight's v%s, so it is kept).\n", have, want)
		return nil
	}
	ctx, cancel := context.WithTimeout(cmd.Context(), time.Minute)
	defer cancel()
	if err := launch.InstallPlugin(ctx, env.Fetcher, *res.Status.Plugin, env.CreatorDir); err != nil {
		fmt.Fprintf(cmd.ErrOrStderr(), "✕ Couldn't update the FaithTech plugin to v%s: %v\n", want, err)
		return exitError{code: 1}
	}
	fmt.Fprintf(out, "✓ Updated the FaithTech plugin to v%s (tonight's version).\n", want)
	return nil
}
