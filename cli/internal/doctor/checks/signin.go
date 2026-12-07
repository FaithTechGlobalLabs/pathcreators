package checks

import (
	"context"
	"errors"
	"fmt"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/signin"
)

func init() {
	framework.Register(signinCheck{load: loadSession, verify: whoAmI, now: time.Now})
}

// signinCheck reports whether this computer is signed in to PathCreators, and whether the
// server still accepts that sign-in.
type signinCheck struct {
	load   func() session
	verify func(ctx context.Context, server, token string) (signin.WhoAmI, error)
	now    func() time.Time
}

func (signinCheck) ID() string    { return "signin" }
func (signinCheck) Title() string { return "PathCreators sign-in" }
func (signinCheck) Order() int    { return 20 }

func (c signinCheck) Run(ctx context.Context) framework.Result {
	s := c.load()
	cred := s.Cred
	switch {
	case errors.Is(s.Err, keychain.ErrNotFound):
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("This computer isn't signed in to PathCreators (%s), so Claude Code can't use the AI gateway.", plain(s.Server)),
			Fix:     `Run "creator setup" (or "creator login") and approve the sign-in in your browser.`,
		}
	case s.Err != nil:
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("Creator can't read your saved sign-in: %v", s.Err),
			Fix:     `Run "creator logout", then "creator login".`,
		}
	case cred.Expired(c.now()):
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("Your sign-in for team %s ended on %s.", plain(cred.Team), cred.ExpiresAt.Local().Format("2 Jan 2006 15:04")),
			Fix:     `Run "creator login" to sign in for your current event.`,
		}
	}
	saved := fmt.Sprintf("saved in %s", plain(s.Where))
	me, err := c.verify(ctx, s.Server, cred.Token)
	switch {
	case errors.Is(err, signin.ErrUnauthorized):
		return framework.Result{
			Status:  framework.Fail,
			Message: "PathCreators no longer accepts your saved sign-in: it was signed out, it ended, or your team changed.",
			Fix:     `Run "creator setup" (or "creator login") to sign in again.`,
		}
	case err != nil:
		return framework.Result{
			Status:  framework.Warn,
			Message: fmt.Sprintf("Signed in as %s on team %s (%s), but PathCreators couldn't be reached to confirm it: %v", plain(cred.Builder), plain(cred.Team), saved, err),
			Fix:     "Check your internet connection, then run creator doctor again.",
		}
	case !me.AIAccess:
		return framework.Result{
			Status:  framework.Warn,
			Message: fmt.Sprintf("Signed in as %s on team %s, but AI access is off: you aren't an active builder on an approved team right now.", plain(me.Builder.DisplayName), plain(me.Team.Name)),
			Fix:     "Check your team page, or ask your team leader or an organiser.",
		}
	}
	return framework.Result{
		Status:  framework.OK,
		Message: fmt.Sprintf("Signed in as %s on team %s, accepted by PathCreators (%s; access ends %s).", plain(me.Builder.DisplayName), plain(me.Team.Name), saved, me.AccessEndsAt.Local().Format("2 Jan 2006 15:04")),
	}
}

// plain drops control characters from text the server sent, so it can't move the cursor or
// recolour the terminal.
func plain(s string) string {
	out := make([]rune, 0, len(s))
	for _, r := range s {
		if r < 0x20 || r == 0x7f || (r >= 0x80 && r < 0xa0) {
			continue
		}
		out = append(out, r)
	}
	return string(out)
}
