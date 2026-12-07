package steps

import (
	"context"
	"errors"
	"fmt"
	"runtime"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
	"github.com/estephanbe/pathcreators/cli/internal/signin"
	"github.com/estephanbe/pathcreators/cli/internal/version"
)

// signInStep makes sure this computer holds a builder token the server still accepts, so the
// apiKeyHelper (creator token) has something to give Claude Code. It repairs a missing,
// ended or revoked sign-in by running "creator login" (Options.SignIn): the builder approves
// in their browser, and no password is typed here (INS-02).
//
// Offline, a saved sign-in that hasn't ended counts as done: setup can't tell, and forcing a
// new sign-in without a network would only fail ("creator doctor" checks it with the server).
//
// It records only that setup signed in. Undo then signs out (the token is revoked on the
// server when it can be reached, and removed from this computer); a sign-in the builder made
// with "creator login" is theirs and stays.
type signInStep struct {
	env func() (signInEnv, error) // tests replace it
}

type signInEnv struct {
	dir    string
	server string
	vault  signin.Vault
	client *signin.Client
	now    func() time.Time
}

const signInStepID = "signin"

type signInRecord struct {
	SignedInBySetup bool   `json:"signed_in_by_setup"`
	Server          string `json:"server"`
}

func init() { framework.Register(&signInStep{}) }

func (s *signInStep) ID() string { return signInStepID }
func (s *signInStep) Order() int { return 30 }
func (s *signInStep) Title() string {
	return "Sign this computer in to PathCreators (you approve it in your browser; no password here)"
}

func (s *signInStep) environment() (signInEnv, error) {
	if s.env != nil {
		return s.env()
	}
	dir, err := config.Dir()
	if err != nil {
		return signInEnv{}, err
	}
	server, err := config.Server("", dir)
	if err != nil {
		return signInEnv{}, err
	}
	agent := fmt.Sprintf("creator/%s (%s; %s)", version.Get().Version, runtime.GOOS, runtime.GOARCH)
	client := signin.NewClient(server, agent)
	client.HTTP.Timeout = 15 * time.Second
	return signInEnv{
		dir:    dir,
		server: server,
		vault:  signin.Vault{Store: keychain.New(dir, runtime.GOOS)},
		client: client,
		now:    time.Now,
	}, nil
}

// state says why a new sign-in is needed ("" when the saved one is fine).
func (s *signInStep) state(ctx context.Context) (string, error) {
	e, err := s.environment()
	if err != nil {
		return "", err
	}
	cred, _, err := e.vault.Load(e.server)
	switch {
	case errors.Is(err, keychain.ErrNotFound):
		return fmt.Sprintf("this computer isn't signed in to %s yet", e.server), nil
	case err != nil:
		return fmt.Sprintf("the saved sign-in can't be read (%v); a new sign-in replaces it", err), nil
	case cred.Expired(e.now()):
		return fmt.Sprintf("your sign-in ended on %s", cred.ExpiresAt.Local().Format("2 Jan 2006 15:04")), nil
	}
	_, err = e.client.WhoAmI(ctx, cred.Token)
	if errors.Is(err, signin.ErrUnauthorized) {
		return "PathCreators no longer accepts the saved sign-in (it was signed out, or your team changed)", nil
	}
	return "", nil // accepted, or the server can't be reached: keep it
}

func (s *signInStep) Check(ctx context.Context) (bool, error) {
	why, err := s.state(ctx)
	return why == "", err
}

func (s *signInStep) Preview(ctx context.Context) ([]string, error) {
	why, err := s.state(ctx)
	if err != nil {
		return nil, err
	}
	return []string{
		why,
		"will show a web address and a code: approve it in your browser to connect this computer to your team",
	}, nil
}

func (s *signInStep) Apply(ctx context.Context) error {
	if options.SignIn == nil {
		return errors.New(`this computer needs to sign in to PathCreators: run "creator login", then run setup again`)
	}
	if err := options.SignIn(ctx); err != nil {
		return err
	}
	e, err := s.environment()
	if err != nil {
		return err
	}
	return saveRecord(e.dir, signInStepID, signInRecord{SignedInBySetup: true, Server: e.server})
}

func (s *signInStep) HasRecord(context.Context) (bool, error) {
	e, err := s.environment()
	if err != nil {
		return false, err
	}
	var rec signInRecord
	return loadRecord(e.dir, signInStepID, &rec)
}

// Undo signs out the sign-in setup made: revoked on the server if it can be reached, and
// removed from this computer either way.
func (s *signInStep) Undo(ctx context.Context) error {
	e, err := s.environment()
	if err != nil {
		return err
	}
	var rec signInRecord
	found, err := loadRecord(e.dir, signInStepID, &rec)
	if err != nil || !found {
		return err
	}
	server := rec.Server
	if server == "" {
		server = e.server
	}
	cred, _, loadErr := e.vault.Load(server)
	if loadErr == nil {
		client := e.client
		if server != e.server {
			client = signin.NewClient(server, client.UserAgent)
		}
		if err := client.Logout(ctx, cred.Token); err != nil && !errors.Is(err, signin.ErrUnauthorized) {
			note("Couldn't reach PathCreators to end the sign-in there; it ends by itself when the event closes.")
		}
	}
	if err := e.vault.Delete(server); err != nil {
		return fmt.Errorf("couldn't remove the saved sign-in: %w", err)
	}
	if !errors.Is(loadErr, keychain.ErrNotFound) {
		note("Signed out: the builder token was removed from this computer.")
	}
	return saveRecord(e.dir, signInStepID, nil)
}

// Remove (framework.Remover) does nothing: "creator uninstall" ends and removes every saved
// sign-in itself, for every server, before it asks the steps. Being a Remover tells uninstall
// that a damaged record here is nothing to stop for.
func (s *signInStep) Remove(context.Context, framework.RemoveOptions) ([]string, error) {
	return nil, nil
}
