package cmd

import (
	"fmt"

	"github.com/faithtech/pathcreators/cli/internal/config"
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
			server, err := config.NormaliseServer(args[0])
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
	return cmd
}
