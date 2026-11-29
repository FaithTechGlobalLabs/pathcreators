package checks

import (
	"context"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/faithtech/pathcreators/cli/internal/doctor/framework"
	"github.com/faithtech/pathcreators/cli/internal/keychain"
	"github.com/faithtech/pathcreators/cli/internal/signin"
	"github.com/zalando/go-keyring"
)

// TestRegisteredChecks runs the real sign-in check: keep it off the real keychain.
func init() { keyring.MockInit() }

func TestSigninCheck(t *testing.T) {
	now := time.Date(2027, 1, 1, 19, 0, 0, 0, time.UTC)
	cred := signin.Credential{Builder: "Daniel", Team: "Lamplight", ExpiresAt: now.Add(time.Hour)}
	cases := []struct {
		name   string
		load   func() (signin.Credential, string, error)
		status framework.Status
		text   string
	}{
		{"signed in", func() (signin.Credential, string, error) { return cred, "the macOS Keychain", nil }, framework.OK, "Signed in as Daniel on team Lamplight"},
		{"not signed in", func() (signin.Credential, string, error) {
			return signin.Credential{}, "https://pc.example", keychain.ErrNotFound
		}, framework.Warn, "isn't signed in"},
		{"ended", func() (signin.Credential, string, error) {
			old := cred
			old.ExpiresAt = now.Add(-time.Minute)
			return old, "x", nil
		}, framework.Warn, "ended"},
		{"unreadable", func() (signin.Credential, string, error) { return cred, "", errors.New("damaged") }, framework.Fail, "can't read"},
	}
	for _, c := range cases {
		res := signinCheck{load: c.load, now: func() time.Time { return now }}.Run(context.Background())
		if res.Status != c.status || !strings.Contains(res.Message, c.text) {
			t.Errorf("%s: %v %q", c.name, res.Status, res.Message)
		}
		if res.Status != framework.OK && !strings.Contains(res.Fix, "creator login") {
			t.Errorf("%s: Fix should say what to run: %q", c.name, res.Fix)
		}
	}
}
