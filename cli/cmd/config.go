package cmd

import (
	"fmt"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
	"github.com/spf13/cobra"
)

func init() { register(newConfigCmd) }

func newConfigCmd() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "config",
		Short: "Show or change Creator's settings",
		Args:  cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			dir, err := config.Dir()
			if err != nil {
				return err
			}
			server, err := config.Server("", dir)
			if err != nil {
				return err
			}
			fmt.Fprintf(cmd.OutOrStdout(), "server  %s\nfolder  %s\n", server, dir)
			return nil
		},
	}
	cmd.AddCommand(&cobra.Command{
		Use:   "server [address]",
		Short: "Show the PathCreators address, or set it (the installer does this)",
		Args:  cobra.MaximumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			dir, err := config.Dir()
			if err != nil {
				return err
			}
			if len(args) == 0 {
				server, err := config.Server("", dir)
				if err != nil {
					return err
				}
				fmt.Fprintln(cmd.OutOrStdout(), server)
				return nil
			}
			server, err := config.CheckServer(args[0]) // R-03: built-in or local only
			if err != nil {
				return err
			}
			s, err := config.Load(dir)
			if err != nil {
				return err
			}
			s.Server = server
			if err := config.Save(dir, s); err != nil {
				return err
			}
			fmt.Fprintf(cmd.OutOrStdout(), "Creator will use %s.\n", server)
			return nil
		},
	})
	var clear bool
	gateway := &cobra.Command{
		Use:   "gateway [address]",
		Short: "Show or override the AI gateway address setup writes into Claude Code (local development)",
		Long: `Show or override the AI gateway address "creator setup" writes into Claude Code.

Normally the PathCreators server says where its gateway is, and setup checks
that it belongs to the server. An override skips that check: use it only for
local development, with an address you trust. A released Creator accepts only
its own PathCreators gateway (https://gateway.<server>). --clear removes it.`,
		Args: cobra.MaximumNArgs(1),
		RunE: func(cmd *cobra.Command, args []string) error {
			dir, err := config.Dir()
			if err != nil {
				return err
			}
			out := cmd.OutOrStdout()
			if clear {
				if _, err := steps.SetGatewayOverride(dir, ""); err != nil {
					return err
				}
				fmt.Fprintln(out, "Setup will ask the PathCreators server for the gateway address again.")
				return nil
			}
			if len(args) == 0 {
				current, err := steps.GatewayOverride(dir)
				if err != nil {
					return err
				}
				if current == "" {
					fmt.Fprintln(out, "No override: setup asks the PathCreators server.")
				} else {
					fmt.Fprintln(out, current)
				}
				return nil
			}
			if _, err := config.CheckGateway(args[0]); err != nil {
				return err
			}
			saved, err := steps.SetGatewayOverride(dir, args[0])
			if err != nil {
				return err
			}
			fmt.Fprintf(out, "Setup will use %s for the AI gateway.\n", saved)
			if config.DevBuild() {
				fmt.Fprintln(out, "Warning: this address isn't checked against the PathCreators server. Use it only for local development.")
			}
			return nil
		},
	}
	gateway.Flags().BoolVar(&clear, "clear", false, "remove the override")
	cmd.AddCommand(gateway)
	return cmd
}
