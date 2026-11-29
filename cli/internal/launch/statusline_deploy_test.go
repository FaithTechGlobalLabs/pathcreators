package launch

import (
	"context"
	"strings"
	"testing"
	"time"
)

// The status line's last deploy and app address (E10.S4, CRT-03).
func TestStatusLineShowsTheLastDeployAndTheAppAddress(t *testing.T) {
	now := time.Date(2026, 11, 29, 18, 0, 0, 0, time.UTC)
	const url = "https://lamplight.beirut.apps.example"
	cases := []struct {
		state, url, live, want, colour string
	}{
		{"live", url, "aaaaaaa", "✓ app live: " + url, "\x1b[32m"},
		{"deploying", url, "aaaaaaa", "going live…: " + url, "\x1b[33m"},
		{"failed", url, "aaaaaaa", "✕ last change didn't go live (the one before is still up): " + url, "\x1b[31m"},
		// The first deploy failed: nothing was ever live, so nothing "before" is up.
		{"failed", url, "", "✕ first deploy didn't go live (nothing is live yet): " + url, "\x1b[31m"},
		{"never_deployed", url, "", "not live yet: " + url, ""},
		{"live", "", "aaaaaaa", "✓ app live", "\x1b[32m"},
	}
	for _, c := range cases {
		s := status(2*time.Hour, now)
		s.Deploy.State, s.Deploy.AppURL, s.Deploy.LiveSHA = c.state, c.url, c.live
		res := Result{Status: s, Fresh: true}
		line := StatusLine(res, now)
		want := "PathCreators · Team Lamplight · AI budget 34% used · 2 h 0 m left · " + c.want + " · runs Claude Code"
		if line != want {
			t.Errorf("%s: got  %q\nwant %q", c.state, line, want)
		}
		if strings.Contains(line, "\x1b[") {
			t.Errorf("%s: no colour unless asked: %q", c.state, line)
		}
		coloured := StatusLineIn(res, now, Style{Color: true})
		if c.colour != "" && !strings.Contains(coloured, c.colour+c.want+"\x1b[0m") {
			t.Errorf("%s: want the deploy part in %q: %q", c.state, c.colour, coloured)
		}
	}

	// Nothing deployed and no address yet: no deploy part at all.
	s := status(2*time.Hour, now)
	s.Deploy.State = "never_deployed"
	if line := StatusLine(Result{Status: s, Fresh: true}, now); line != "PathCreators · Team Lamplight · AI budget 34% used · 2 h 0 m left · runs Claude Code" {
		t.Errorf("got %q", line)
	}

	// The address comes from the server: control characters can't reach the terminal.
	s.Deploy.State, s.Deploy.AppURL = "live", "https://x.example\x1b[2J\n"
	if line := StatusLineIn(Result{Status: s, Fresh: true}, now, Style{}); strings.ContainsAny(line, "\x1b\n") {
		t.Errorf("control characters in %q", line)
	}
}

// /team-status says the same about a failed first deploy.
func TestCommandBlockOnAFailedFirstDeploy(t *testing.T) {
	now := time.Date(2026, 11, 29, 18, 0, 0, 0, time.UTC)
	s := status(2*time.Hour, now)
	s.Deploy.State, s.Deploy.AppURL = "failed", "https://x.example"
	block := CommandBlock(Result{Status: s, Fresh: true}, now)
	if !strings.Contains(block, "your first deploy didn't go live, so nothing is live yet") || strings.Contains(block, "still up") {
		t.Fatalf("got:\n%s", block)
	}
	s.Deploy.LiveSHA = "aaaaaaa"
	if block := CommandBlock(Result{Status: s, Fresh: true}, now); !strings.Contains(block, "the last good one is still up") {
		t.Fatalf("got:\n%s", block)
	}
}

// Refresh asks now, whatever the cache's age, and keeps the last good status when it fails.
func TestRefreshAsksNowAndKeepsTheLastGoodStatus(t *testing.T) {
	c := &clock{now: time.Date(2026, 11, 29, 18, 0, 0, 0, time.UTC)}
	calls, fail := 0, false
	cache := &Cache{Dir: t.TempDir(), Server: "https://pc.example", Now: c.Now, Fetch: func(context.Context) (*Status, error) {
		calls++
		if fail {
			return nil, &FetchError{Kind: ErrKindUnreachable, Message: "down"}
		}
		s := status(3*time.Hour, c.now)
		s.Deploy.State = "deploying"
		if calls > 1 {
			s.Deploy.State = "live"
		}
		return s, nil
	}}
	if r := cache.Get(context.Background()); r.Status.Deploy.State != "deploying" {
		t.Fatalf("got %+v", r)
	}
	c.now = c.now.Add(5 * time.Second) // well within the minute
	if r := cache.Refresh(context.Background()); calls != 2 || r.Status.Deploy.State != "live" || !r.Fresh {
		t.Fatalf("calls %d, got %+v", calls, r)
	}
	fail = true
	c.now = c.now.Add(5 * time.Second)
	r := cache.Refresh(context.Background())
	if r.Status == nil || r.Status.Deploy.State != "live" || r.Fresh || r.Err == nil {
		t.Fatalf("the last good status, marked old: %+v", r)
	}
	if line := StatusLine(r, c.now); !strings.Contains(line, "✓ app live") || !strings.Contains(line, "as of") {
		t.Fatalf("got %q", line)
	}
}
