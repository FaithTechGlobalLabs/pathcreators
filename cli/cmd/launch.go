package cmd

// "creator" with no arguments (E06.S6, CRT-01, CRT-02): banner, pre-flight, then the official
// Claude Code in the team repo. Also the shared pieces the session commands use: the cached
// team status (statusline.go, hook.go, session.go, helpme.go).

import (
	"context"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/launch"
	"github.com/estephanbe/pathcreators/cli/internal/release"
	setupsteps "github.com/estephanbe/pathcreators/cli/internal/setup/steps"
	"github.com/estephanbe/pathcreators/cli/internal/version"
	"github.com/spf13/cobra"
)

// execClaude starts Claude Code (tests replace it).
var execClaude = launch.Exec

// cacheDir is Creator's cache folder ("creator uninstall" removes it).
func cacheDir() (string, error) {
	base, err := os.UserCacheDir()
	if err != nil {
		return "", fmt.Errorf("can't find your cache folder: %w", err)
	}
	name := "PathCreators"
	if runtime.GOOS != "darwin" && runtime.GOOS != "windows" {
		name = "pathcreators"
	}
	return filepath.Join(base, name), nil
}

// newLaunchEnv builds the launch environment for the configured server. fetchTimeout bounds
// the one status request it may make (the status line can't wait long).
func newLaunchEnv(fetchTimeout time.Duration) (*launch.Env, error) {
	acct, err := openAccount("")
	if err != nil {
		return nil, err
	}
	cache, err := cacheDir()
	if err != nil {
		return nil, err
	}
	exe, err := os.Executable()
	if err != nil {
		return nil, err
	}
	if resolved, err := filepath.EvalSymlinks(exe); err == nil {
		exe = resolved
	}
	home, _ := os.UserHomeDir()
	token := func() (string, error) {
		cred, _, err := acct.vault.Load(acct.server)
		if errors.Is(err, keychain.ErrNotFound) {
			return "", &launch.FetchError{Kind: launch.ErrKindNoSignIn, Message: "this computer isn't signed in to PathCreators"}
		}
		if err != nil {
			return "", err
		}
		if cred.Expired(nowFunc()) {
			return "", fmt.Errorf("your sign-in ended on %s", formatTime(cred.ExpiresAt))
		}
		return cred.Token, nil
	}
	httpClient := &http.Client{Timeout: fetchTimeout, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	env := &launch.Env{
		Server:     acct.server,
		CreatorDir: acct.dir,
		CacheDir:   cache,
		Exe:        exe,
		Home:       home,
		Version:    version.Get().Version,
		Token:      token,
		Cache: &launch.Cache{
			Dir:    cache,
			Server: acct.server,
			Now:    nowFunc,
		},
		Gateway: func(ctx context.Context) (string, error) {
			url, _, err := setupsteps.Gateway(ctx)
			return url, err
		},
		Probe:       probe,
		Fetcher:     release.NewFetcher(acct.server, userAgent()),
		LookPath:    exec.LookPath,
		Getwd:       os.Getwd,
		Git:         launch.RunGit,
		RepoFolders: setupsteps.TeamRepoFolders,
		Now:         nowFunc,
	}
	if t, err := token(); err == nil {
		env.Cache.Who = launch.TokenIdentity(t)
		env.Cache.Fetch = func(ctx context.Context) (*launch.Status, error) {
			return launch.Fetch(ctx, httpClient, acct.server, t, userAgent())
		}
	}
	return env, nil
}

func probe(ctx context.Context, url string) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return err
	}
	resp, err := (&http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}).Do(req)
	if err != nil {
		return err
	}
	resp.Body.Close()
	if resp.StatusCode >= 500 {
		return fmt.Errorf("HTTP %d", resp.StatusCode)
	}
	return nil
}

func styleFor(w io.Writer) launch.Style {
	f, ok := w.(*os.File)
	return launch.Style{Color: ok && isTerminal(f) && os.Getenv("NO_COLOR") == ""}
}

// runLaunch is "creator" with no arguments; extra are arguments for claude (after "--").
func runLaunch(cmd *cobra.Command, extra []string) error {
	errOut := cmd.ErrOrStderr()
	env, err := newLaunchEnv(4 * time.Second)
	if err != nil {
		return err
	}
	plan := launch.Preflight(cmd.Context(), env)
	now := nowFunc()
	fmt.Fprint(errOut, launch.Banner(plan.Status, now, styleFor(errOut)))
	plan.Report(errOut, false)
	record := launch.StartRecord(plan, env.Version, now)
	if plan.Failed() {
		record.Event = "preflight_failed"
		_ = launch.AppendSession(env.CacheDir, record)
		fmt.Fprintln(errOut, "\nClaude Code didn't start: see the line marked ✕ above for what to do.")
		return exitError{code: 1}
	}
	settings, err := launch.WriteSessionSettings(env.CacheDir, launch.SessionSettings(env.Exe, plan.Gateway, plan.Status))
	if err != nil {
		return fmt.Errorf("couldn't write the session settings: %w", err)
	}
	_ = launch.AppendSession(env.CacheDir, record)
	fmt.Fprintf(errOut, "Starting Claude Code in %s …\n\n", launch.Tilde(plan.RepoDir, env.Home))
	err = execClaude(plan.Claude, launch.ClaudeArgs(plan, settings, extra), plan.RepoDir)
	var code launch.ExitCode
	if errors.As(err, &code) {
		return exitError{code: int(code)}
	}
	if err != nil {
		return fmt.Errorf("couldn't start Claude Code: %w", err)
	}
	return nil
}

// forgetSessionCache removes the cached team status (on login, sign-out and uninstall), so a
// status cached for one sign-in is never shown for another.
func forgetSessionCache() {
	if dir, err := cacheDir(); err == nil {
		(&launch.Cache{Dir: dir}).Forget()
	}
}

// sessionResult is the cached team status (asking the server at most once a minute).
func sessionResult(ctx context.Context, timeout time.Duration) (launch.Result, *launch.Env) {
	env, err := newLaunchEnv(timeout)
	if err != nil {
		return launch.Result{Err: &launch.FetchError{Kind: launch.ErrKindUnavailable, Message: err.Error()}}, nil
	}
	ctx, cancel := context.WithTimeout(ctx, timeout+time.Second)
	defer cancel()
	return env.Cache.Get(ctx), env
}
