package checks

import (
	"context"
	"errors"
	"fmt"
	"runtime"
	"time"

	"github.com/faithtech/pathcreators/cli/internal/config"
	"github.com/faithtech/pathcreators/cli/internal/doctor/framework"
	"github.com/faithtech/pathcreators/cli/internal/keychain"
	"github.com/faithtech/pathcreators/cli/internal/signin"
)

func init() {
	framework.Register(signinCheck{load: loadSavedSignIn, now: time.Now})
}

// loadSavedSignIn reads the saved sign-in for the configured server, without
// contacting it (doctor only looks).
func loadSavedSignIn() (signin.Credential, string, error) {
	dir, err := config.Dir()
	if err != nil {
		return signin.Credential{}, "", err
	}
	server, err := config.Server("", dir)
	if err != nil {
		return signin.Credential{}, "", err
	}
	store := keychain.New(dir, runtime.GOOS)
	cred, kind, err := signin.Vault{Store: store}.Load(server)
	if err != nil {
		return cred, server, err
	}
	return cred, store.Describe(kind), nil
}

// signinCheck reports whether this computer is signed in to PathCreators.
type signinCheck struct {
	load func() (signin.Credential, string, error)
	now  func() time.Time
}

func (signinCheck) ID() string    { return "signin" }
func (signinCheck) Title() string { return "PathCreators sign-in" }
func (signinCheck) Order() int    { return 20 }

func (c signinCheck) Run(context.Context) framework.Result {
	cred, where, err := c.load()
	switch {
	case errors.Is(err, keychain.ErrNotFound):
		return framework.Result{
			Status:  framework.Warn,
			Message: fmt.Sprintf("This computer isn't signed in to PathCreators (%s).", where),
			Fix:     `Run "creator login" and approve the sign-in in your browser.`,
		}
	case err != nil:
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("Creator can't read your saved sign-in: %v", err),
			Fix:     `Run "creator logout", then "creator login".`,
		}
	case cred.Expired(c.now()):
		return framework.Result{
			Status:  framework.Warn,
			Message: fmt.Sprintf("Your sign-in for team %s ended on %s.", cred.Team, cred.ExpiresAt.Local().Format("2 Jan 2006 15:04")),
			Fix:     `Run "creator login" to sign in for your current event.`,
		}
	}
	return framework.Result{
		Status:  framework.OK,
		Message: fmt.Sprintf("Signed in as %s on team %s until %s (saved in %s).", cred.Builder, cred.Team, cred.ExpiresAt.Local().Format("2 Jan 2006 15:04"), where),
	}
}
