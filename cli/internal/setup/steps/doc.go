// Package steps holds the individual steps run by "creator setup".
//
// Steps so far: claude_install.go (Claude Code is installed), claude_settings.go (Claude
// Code points at the AI gateway; claude_inspect.go has what doctor and uninstall read from
// it) and signin.go (this computer holds a builder token the server accepts), sharing
// claude_common.go. To add one:
//
//  1. Create one new file in this folder, for example claude_settings.go.
//
//  2. Define a type that implements framework.Step (ID, Title, Order,
//     Check, Apply, Undo). Every step must be reversible: Undo puts the
//     computer back the way it was, and all three methods are safe to run
//     more than once.
//
//  3. Register it from init():
//
//     func init() { framework.Register(claudeSettings{}) }
//
// Every step also implements framework.Previewer (setup lists exactly what it will change
// before it asks) and framework.Recorder (undo works from a record, offline); a step that
// changes files implements framework.Remover too, so "creator uninstall" can clean up when
// the record is lost or damaged. TestEveryStepPreviewsAndRecords enforces this.
//
// Re-running setup is how a builder repairs drift (INS-08): Check must notice anything that
// drifted, and Apply must fix it without duplicating anything.
//
// Rules:
//
//   - ID is short, lower case, and uses dashes: "claude-settings".
//   - Title is plain language for someone new to computers:
//     "Save your FaithTech settings for Claude Code".
//   - Order leaves gaps (10, 20, 30, ...) so steps can be added in between.
//   - Never read or write the real home directory in tests; give the step a
//     directory field and point it at t.TempDir().
//
// main.go imports this package for its side effects, so a new file is all
// that is needed; nothing else has to change. The test in this package checks
// every registered step.
package steps
