package cmd

import (
	"context"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"runtime"
	"slices"
	"strings"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
	setupsteps "github.com/estephanbe/pathcreators/cli/internal/setup/steps"
	"github.com/estephanbe/pathcreators/cli/internal/signin"
	"github.com/spf13/cobra"
)

func init() { register(newUninstallCmd) }

// Where uninstall looks for Creator's own files. Tests replace these.
var (
	uninstallExecutable = os.Executable
	uninstallCacheDir   = os.UserCacheDir
)

func newUninstallCmd() *cobra.Command {
	var dryRun, yes, removeClaude bool
	cmd := &cobra.Command{
		Use:   "uninstall",
		Short: "Remove PathCreators from this computer (Claude Code is kept)",
		Long: `Remove PathCreators from this computer.

Uninstall first lists everything it will remove, then asks. It removes:
  - your PathCreators sign-in (the builder token is ended on the server
    when it can be reached, and removed from the keychain or credentials file);
  - the changes setup made to Claude Code's settings, putting back what was
    there before (your other Claude Code settings stay as they are);
  - Creator's own settings folder, and the creator program itself.

Claude Code stays installed, with its own settings: it is yours, and works
without PathCreators. Add --remove-claude-code to remove it too. Your
projects and repository clones are never touched.

It is safe to run on a half-set-up or damaged setup, and to run again.`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			return runUninstall(cmd, dryRun, yes, removeClaude)
		},
	}
	cmd.Flags().BoolVar(&dryRun, "dry-run", false, "show what would be removed, without removing anything")
	cmd.Flags().BoolVarP(&yes, "yes", "y", false, "remove without asking first (everything is still listed)")
	cmd.Flags().BoolVar(&removeClaude, "remove-claude-code", false, "also remove Claude Code (only if Anthropic's native installer put it there)")
	return cmd
}

// signInToRemove is one saved sign-in: the server it is for, and its token if readable.
type signInToRemove struct {
	server string
	token  string // "" when the saved entry is damaged
	where  string
}

type uninstallPlan struct {
	dir      string
	store    *keychain.Store
	signIns  []signInToRemove
	files    []string // Creator's folders and program
	exe      string   // the creator program to remove ("" if not ours to remove)
	keepExe  string   // why the program stays (a package manager owns it), for the builder
	problems []string // things found damaged while looking (reported, never fatal)
}

func runUninstall(cmd *cobra.Command, dryRun, yes, removeClaude bool) error {
	ctx := cmd.Context()
	out, errOut := cmd.OutOrStdout(), cmd.ErrOrStderr()
	setupsteps.Configure(setupsteps.Options{Out: out, RemoveClaudeCode: removeClaude})
	defer setupsteps.Configure(setupsteps.Options{})
	steps := setupSteps()

	plan, err := planUninstall()
	if err != nil {
		return err
	}

	fmt.Fprintln(out, "Uninstall will remove:")
	for _, s := range plan.signIns {
		fmt.Fprintf(out, "  - your PathCreators sign-in for %s (in %s)\n", s.server, s.where)
	}
	fmt.Fprintln(out, "  - these changes setup made:")
	sum, removeErr := framework.RemoveAll(ctx, steps, framework.Options{DryRun: true, Out: indent(out, "      ")})
	if len(sum.Changed) == 0 && removeErr == nil {
		fmt.Fprintln(out, "      (none left)")
	}
	for _, f := range plan.files {
		fmt.Fprintf(out, "  - %s\n", f)
	}
	if plan.keepExe != "" {
		fmt.Fprintf(out, "  Note: %s\n", plan.keepExe)
	}
	for _, p := range plan.problems {
		fmt.Fprintf(out, "  Note: %s\n", p)
	}
	if removeClaude {
		fmt.Fprintln(out, "It keeps Claude Code's own settings, your projects and repository clones.")
	} else {
		fmt.Fprintln(out, "It keeps Claude Code (add --remove-claude-code to remove it), its own settings, your projects and repository clones.")
	}
	if dryRun {
		fmt.Fprintln(out, "\nDry run: nothing was removed.")
		return nil
	}
	if !yes {
		agreed, err := ask(cmd.InOrStdin(), out, "Remove PathCreators from this computer?", "uninstall")
		if err != nil {
			fmt.Fprintf(errOut, "\n%v\n", err)
			return exitError{code: 1}
		}
		if !agreed {
			fmt.Fprintln(out, "Nothing was removed.")
			return nil
		}
	}
	fmt.Fprintln(out)

	var failed []string
	var withFolder []signInToRemove // only in a damaged credentials file: it goes with the folder
	// 1. Sign-ins: end each on its server (best effort, it ends by itself at the event's
	//    close anyway), then remove it from this computer.
	for _, s := range plan.signIns {
		if s.token != "" {
			rctx, cancel := context.WithTimeout(ctx, 10*time.Second)
			err := signin.NewClient(s.server, userAgent()).Logout(rctx, s.token)
			cancel()
			if err != nil && !errors.Is(err, signin.ErrUnauthorized) {
				fmt.Fprintf(out, "Couldn't reach %s to end the sign-in there; it ends by itself when the event closes.\n", s.server)
			}
		}
		err := plan.store.Delete(s.server)
		switch {
		case err == nil:
			fmt.Fprintf(out, "Removed: your PathCreators sign-in for %s\n", s.server)
		case errors.Is(err, keychain.ErrMayRemain):
			failed = append(failed, fmt.Sprintf("your sign-in for %s may remain in your keychain (%v)", s.server, err))
		case errors.Is(err, keychain.ErrDamaged):
			withFolder = append(withFolder, s)
		default:
			failed = append(failed, fmt.Sprintf("your sign-in for %s (%v)", s.server, err))
		}
	}

	forgetSessionCache() // E06.S6: the cached team status (its folder goes in step 3 too)

	// 2. Setup's changes, from its records, with a fallback for damaged records.
	if _, err := framework.RemoveAll(ctx, steps, framework.Options{Out: out}); err != nil {
		failed = append(failed, "some of setup's changes (the messages above say which)")
	}

	// Anything left so far means Creator's folder (with setup's record of what it changed) and
	// the program must stay, so that "creator uninstall" can finish the job once it is fixed.
	if len(failed) > 0 {
		fmt.Fprintln(errOut, "\nUninstall couldn't remove:")
		for _, f := range failed {
			fmt.Fprintf(errOut, "  - %s\n", f)
		}
		fmt.Fprintln(errOut, "So it kept, on purpose, what it needs to finish later:")
		for _, d := range creatorFolders(plan.dir) {
			if exists(d) {
				fmt.Fprintf(errOut, "  - Creator's folder %s (with setup's record of what it changed)\n", d)
			}
		}
		if plan.exe != "" {
			fmt.Fprintf(errOut, "  - the creator program %s\n", plan.exe)
		}
		fmt.Fprintln(errOut, "Fix the problem the messages above describe, then run \"creator uninstall\" again (it is safe to repeat).")
		return exitError{code: 1}
	}

	// 3. Creator's own folders, then the program itself.
	for _, dir := range creatorFolders(plan.dir) {
		if err := os.RemoveAll(dir); err != nil {
			failed = append(failed, fmt.Sprintf("%s (%v)", dir, err))
		} else if exists(dir) {
			failed = append(failed, dir)
		}
	}
	for _, s := range withFolder {
		if _, _, err := plan.store.Get(s.server); errors.Is(err, keychain.ErrNotFound) {
			fmt.Fprintf(out, "Removed: your PathCreators sign-in for %s\n", s.server)
		} else {
			failed = append(failed, fmt.Sprintf("your sign-in for %s (%v)", s.server, err))
		}
	}
	switch {
	case plan.keepExe != "":
		fmt.Fprintln(out, plan.keepExe)
	case plan.exe == "":
	case runtime.GOOS == "windows":
		// A running program can't delete itself on Windows.
		fmt.Fprintf(out, "To finish, delete the creator program yourself: del \"%s\"\n", plan.exe)
	default:
		if err := os.Remove(plan.exe); err != nil && !errors.Is(err, fs.ErrNotExist) {
			failed = append(failed, fmt.Sprintf("%s (%v)", plan.exe, err))
		}
	}

	if len(failed) > 0 {
		fmt.Fprintln(errOut, "\nUninstall finished, but these couldn't be removed:")
		for _, f := range failed {
			fmt.Fprintf(errOut, "  - %s\n", f)
		}
		fmt.Fprintln(errOut, "Remove them yourself, or fix what the messages say and run \"creator uninstall\" again.")
		return exitError{code: 1}
	}
	fmt.Fprintln(out, "\nPathCreators was removed from this computer.")
	if !removeClaude {
		fmt.Fprintln(out, "Claude Code is still installed. It works on its own: sign in to it with your own account (/login).")
	}
	return nil
}

// planUninstall finds everything of ours, tolerating damaged files: a damaged config.json or
// credentials file is noted, and uninstall still removes all it can.
func planUninstall() (uninstallPlan, error) {
	dir, err := config.Dir()
	if err != nil {
		return uninstallPlan{}, err
	}
	plan := uninstallPlan{dir: dir, store: newStore(dir)}

	servers, err := plan.store.Accounts()
	if err != nil {
		plan.problems = append(plan.problems, fmt.Sprintf("part of the saved sign-ins can't be read (%v); the files are removed with Creator's folder", err))
	}
	if s, err := config.Server("", dir); err == nil {
		servers = append(servers, s)
	} else {
		plan.problems = append(plan.problems, fmt.Sprintf("Creator's settings can't be read (%v); they are removed anyway", err))
	}
	if s, err := config.NormaliseServer(config.DefaultServer); err == nil {
		servers = append(servers, s)
	}
	slices.Sort(servers)
	vault := signin.Vault{Store: plan.store}
	for _, server := range slices.Compact(servers) {
		cred, kind, err := vault.Load(server)
		switch {
		case errors.Is(err, keychain.ErrNotFound):
			continue
		case err != nil && kind == "" && errors.Is(err, keychain.ErrDamaged):
			plan.problems = append(plan.problems, fmt.Sprintf("couldn't check for a sign-in for %s (%v)", server, err))
			continue
		case err != nil && kind == "":
			// The keychain didn't answer: still try to remove it (and say if that fails).
			plan.signIns = append(plan.signIns, signInToRemove{server: server, where: fmt.Sprintf("%s, which can't be read right now", keychain.KeychainName(runtime.GOOS))})
			continue
		}
		plan.signIns = append(plan.signIns, signInToRemove{server: server, token: cred.Token, where: plan.store.Describe(kind)})
	}

	for _, d := range creatorFolders(dir) {
		if exists(d) {
			plan.files = append(plan.files, fmt.Sprintf("Creator's folder %s", d))
		}
	}
	if exe, err := uninstallExecutable(); err == nil {
		if resolved, err := filepath.EvalSymlinks(exe); err == nil {
			exe = resolved
		}
		name := strings.TrimSuffix(strings.ToLower(filepath.Base(exe)), ".exe")
		switch manager := packageManager(exe); {
		case name != "creator" || strings.Contains(filepath.ToSlash(exe), "/go-build"):
		case manager != "":
			plan.keepExe = fmt.Sprintf("The creator program %s was installed by a package manager, so uninstall leaves it. Remove it with: %s", exe, manager)
		default:
			plan.exe = exe
			plan.files = append(plan.files, fmt.Sprintf("the creator program %s", exe))
		}
	}
	return plan, nil
}

// packageManager is the command that removes creator when a package manager installed it
// (Homebrew, Scoop, the system's own under /usr), or "".
func packageManager(exe string) string {
	p := strings.ToLower(strings.ReplaceAll(exe, `\`, "/"))
	switch {
	case strings.Contains(p, "/cellar/") || strings.Contains(p, "/homebrew/") || strings.Contains(p, "/linuxbrew/"):
		return "brew uninstall creator"
	case strings.Contains(p, "/scoop/"):
		return "scoop uninstall creator"
	case strings.HasPrefix(p, "/usr/") && !strings.HasPrefix(p, "/usr/local/"):
		return "your system's package manager (for example: sudo apt remove creator)"
	}
	return ""
}

// creatorFolders are Creator's settings folder and its cache folder, if it has one, each
// once (on a case-insensitive disk "pathcreators" and "PathCreators" are one folder). Only
// folders named for PathCreators are ever returned, whatever the environment says.
func creatorFolders(dir string) []string {
	var candidates []string
	if isOurs(dir) {
		candidates = append(candidates, dir)
	}
	if cache, err := uninstallCacheDir(); err == nil {
		for _, name := range []string{"pathcreators", "PathCreators"} {
			if d := filepath.Join(cache, name); exists(d) {
				candidates = append(candidates, d)
			}
		}
	}
	var out []string
	var seen []os.FileInfo
next:
	for _, d := range candidates {
		info, err := os.Stat(d)
		if err == nil {
			for _, s := range seen {
				if os.SameFile(s, info) {
					continue next
				}
			}
			seen = append(seen, info)
		} else if slices.Contains(out, d) {
			continue
		}
		out = append(out, d)
	}
	return out
}

func isOurs(dir string) bool {
	base := filepath.Base(dir)
	return base == "pathcreators" || base == "PathCreators"
}

func exists(path string) bool {
	_, err := os.Lstat(path)
	return err == nil
}

// indent prefixes every line written to w.
func indent(w io.Writer, prefix string) io.Writer {
	return &indenter{w: w, prefix: prefix, start: true}
}

type indenter struct {
	w      io.Writer
	prefix string
	start  bool
}

func (i *indenter) Write(p []byte) (int, error) {
	var b strings.Builder
	for _, c := range string(p) {
		if i.start {
			b.WriteString(i.prefix)
			i.start = false
		}
		b.WriteRune(c)
		if c == '\n' {
			i.start = true
		}
	}
	if _, err := io.WriteString(i.w, b.String()); err != nil {
		return 0, err
	}
	return len(p), nil
}
