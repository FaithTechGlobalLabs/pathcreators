package checks

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/signin"
	"github.com/zalando/go-keyring"
)

// TestRegisteredChecks runs the real checks: keep them off the real keychain.
func init() { keyring.MockInit() }

var testNow = time.Date(2027, 1, 1, 19, 0, 0, 0, time.UTC)

const testToken = "pcb_" + "testtokentesttokentesttokentesttokentesttok"

func signedInSession() session {
	return session{
		Server: "https://pc.example",
		Cred:   signin.Credential{Token: testToken, Builder: "Daniel", Team: "Lamplight", ExpiresAt: testNow.Add(time.Hour)},
		Where:  "the macOS Keychain",
	}
}

func TestSigninCheck(t *testing.T) {
	me := signin.WhoAmI{Builder: signin.Builder{DisplayName: "Daniel"}, Team: signin.Team{Name: "Lamplight"}, AIAccess: true, AccessEndsAt: testNow.Add(time.Hour)}
	accepts := func(context.Context, string, string) (signin.WhoAmI, error) { return me, nil }
	ended := signedInSession()
	ended.Cred.ExpiresAt = testNow.Add(-time.Minute)
	noAccess := me
	noAccess.AIAccess = false
	cases := []struct {
		name   string
		s      session
		verify func(context.Context, string, string) (signin.WhoAmI, error)
		status framework.Status
		text   string
	}{
		{"signed in and accepted", signedInSession(), accepts, framework.OK, "accepted by PathCreators"},
		{"not signed in", session{Server: "https://pc.example", Err: keychain.ErrNotFound}, accepts, framework.Fail, "isn't signed in"},
		{"ended", ended, accepts, framework.Fail, "ended"},
		{"unreadable", session{Err: errors.New("damaged")}, accepts, framework.Fail, "can't read"},
		{"revoked on the server", signedInSession(), func(context.Context, string, string) (signin.WhoAmI, error) {
			return signin.WhoAmI{}, signin.ErrUnauthorized
		}, framework.Fail, "no longer accepts"},
		{"server unreachable", signedInSession(), func(context.Context, string, string) (signin.WhoAmI, error) {
			return signin.WhoAmI{}, errors.New("connection refused")
		}, framework.Warn, "couldn't be reached"},
		{"no AI access", signedInSession(), func(context.Context, string, string) (signin.WhoAmI, error) { return noAccess, nil }, framework.Warn, "AI access is off"},
	}
	for _, c := range cases {
		res := signinCheck{load: func() session { return c.s }, verify: c.verify, now: func() time.Time { return testNow }}.Run(context.Background())
		if res.Status != c.status || !strings.Contains(res.Message, c.text) {
			t.Errorf("%s: %v %q", c.name, res.Status, res.Message)
		}
		if res.Status != framework.OK && res.Fix == "" {
			t.Errorf("%s: Fix should say what to do", c.name)
		}
		if strings.Contains(res.Message+res.Fix, testToken) {
			t.Errorf("%s: the token was printed", c.name)
		}
	}
}
