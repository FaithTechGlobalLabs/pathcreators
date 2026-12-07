package checks

// Shared by the checks that talk to PathCreators with the builder's sign-in (signin.go,
// gateway.go, quota.go), and by later checks that need it (repository, MCP...): load the
// saved sign-in once per check, never print the token, bound every network call.

import (
	"context"
	"runtime"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
	"github.com/estephanbe/pathcreators/cli/internal/signin"
	"github.com/estephanbe/pathcreators/cli/internal/version"
)

// networkTimeout bounds each call a check makes, so an unreachable service can't hold up
// the whole report.
const networkTimeout = 8 * time.Second

// session is the saved sign-in for the configured server. Err is keychain.ErrNotFound when
// this computer isn't signed in.
type session struct {
	Server string
	Cred   signin.Credential
	Where  string // where the sign-in is saved, for a person
	Err    error
}

// loadSession reads the saved sign-in without contacting the server.
func loadSession() session {
	dir, err := config.Dir()
	if err != nil {
		return session{Err: err}
	}
	server, err := config.Server("", dir)
	if err != nil {
		return session{Err: err}
	}
	store := keychain.New(dir, runtime.GOOS)
	cred, kind, err := signin.Vault{Store: store}.Load(server)
	where := ""
	if kind != "" {
		where = store.Describe(kind)
	}
	return session{Server: server, Cred: cred, Where: where, Err: err}
}

// signedIn reports whether s holds a token worth sending (present and not ended).
func (s session) signedIn(now time.Time) bool { return s.Err == nil && !s.Cred.Expired(now) }

func newClient(server string) *signin.Client {
	c := signin.NewClient(server, "creator/"+version.Get().Version+" (doctor)")
	c.HTTP.Timeout = networkTimeout
	return c
}

// whoAmI asks the server who the token belongs to.
func whoAmI(ctx context.Context, server, token string) (signin.WhoAmI, error) {
	return newClient(server).WhoAmI(ctx, token)
}

// gatewayAddress is the AI gateway, checked against the server (or the local override).
// Checks send the builder token only there, never to an address read from settings.json.
func gatewayAddress(ctx context.Context) (string, bool, error) {
	ctx, cancel := context.WithTimeout(ctx, networkTimeout)
	defer cancel()
	return steps.Gateway(ctx)
}
