package cmd

import "github.com/spf13/cobra"

// factories builds each subcommand. Every command file in this package adds
// itself here from init():
//
//	func init() { register(newHelloCmd) }
//
// Factories, not command values, are stored so that each call to newRootCmd
// (one per test) gets fresh commands with fresh flag values.
var factories []func() *cobra.Command

// register adds a subcommand to "creator". Adding a command means adding one
// file to this folder; root.go does not change.
func register(factory func() *cobra.Command) {
	factories = append(factories, factory)
}
