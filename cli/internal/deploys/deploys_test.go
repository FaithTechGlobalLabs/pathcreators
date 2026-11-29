package deploys

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
	"time"
)

const (
	appURL = "https://lamplight.beirut.apps.example"
	ours   = "c0ffee1111111111111111111111111111111111"
	before = "aaaaaaa000000000000000000000000000000000"
	newer  = "beef222222222222222222222222222222222222"
)

func deploy(sha, status string, started time.Time, message string) map[string]any {
	d := map[string]any{
		"id": "d-" + sha[:7], "commit_sha": sha, "short_sha": sha[:7], "status": status,
		"started_at": started.Format(time.RFC3339), "finished_at": nil,
		"log_url": "https://github.com/faithtech-pc/lamplight/actions/runs/4242/attempts/1",
		"actor":   "maya-builds", "message": nil,
	}
	if status != InProgress {
		d["finished_at"] = started.Add(time.Minute).Format(time.RFC3339)
	}
	if message != "" {
		d["message"] = message
	}
	return d
}

// script is the server: each request gets the next answer (the last one repeats).
type script struct {
	mu      sync.Mutex
	answers []map[string]any
	calls   int
	token   string
}

func (s *script) serve(t *testing.T) *httptest.Server {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != Path || r.Header.Get("Authorization") != "Bearer "+s.token {
			w.WriteHeader(http.StatusUnauthorized)
			return
		}
		s.mu.Lock()
		answer := s.answers[min(s.calls, len(s.answers)-1)]
		s.calls++
		s.mu.Unlock()
		_ = json.NewEncoder(w).Encode(answer)
	}))
	t.Cleanup(srv.Close)
	return srv
}

func team(state string, live map[string]any, recent ...map[string]any) map[string]any {
	var latest any
	if len(recent) > 0 {
		latest = recent[0]
	}
	if recent == nil {
		recent = []map[string]any{}
	}
	return map[string]any{"team_id": "t1", "state": state, "app_url": appURL, "live": live, "latest": latest, "recent": recent}
}

type fakeClock struct{ now time.Time }

func (c *fakeClock) Now() time.Time { return c.now }
func (c *fakeClock) Sleep(_ context.Context, d time.Duration) error {
	c.now = c.now.Add(d)
	return nil
}

func follow(t *testing.T, s *script, contains func(context.Context, string, string) bool) (Outcome, string, error) {
	t.Helper()
	return followWith(t, s, func(f *Follow) { f.Contains = contains })
}

func followWith(t *testing.T, s *script, set func(*Follow)) (Outcome, string, error) {
	t.Helper()
	srv := s.serve(t)
	clock := &fakeClock{now: time.Date(2026, 11, 29, 19, 0, 0, 0, time.UTC)}
	var out bytes.Buffer
	f := &Follow{
		Client:         &Client{HTTP: srv.Client(), Server: srv.URL, Token: s.token},
		Commit:         ours,
		Every:          10 * time.Second,
		Timeout:        5 * time.Minute,
		Out:            &out,
		Now:            clock.Now,
		Sleep:          clock.Sleep,
		NotStartedHint: time.Minute,
	}
	set(f)
	outcome, _, err := f.Run(context.Background())
	return outcome, out.String(), err
}

func TestFollowFromPushToLive(t *testing.T) {
	t0 := time.Date(2026, 11, 29, 18, 0, 0, 0, time.UTC)
	old := deploy(before, Succeeded, t0, "")
	s := &script{token: "pcb_x", answers: []map[string]any{
		team("live", old, old), // the push hasn't reached the workflow yet: "live" is the old one
		team("deploying", old, deploy(ours, InProgress, t0.Add(time.Hour), ""), old),
		team("deploying", old, deploy(ours, InProgress, t0.Add(time.Hour), ""), old),
		team("live", deploy(ours, Succeeded, t0.Add(time.Hour), ""), deploy(ours, Succeeded, t0.Add(time.Hour), ""), old),
	}}
	outcome, out, err := follow(t, s, nil)
	if err != nil || outcome != Live {
		t.Fatalf("outcome %v, err %v\n%s", outcome, err, out)
	}
	want := "Following the deploy of c0ffee1.\n" +
		"Waiting for the deploy of c0ffee1 to start…\n" +
		"Going live: checking c0ffee1 for passwords and keys, building and starting your app…\n" +
		"✓ Live: c0ffee1 is live at " + appURL + "\n"
	if out != want {
		t.Fatalf("got:\n%s\nwant:\n%s", out, want)
	}
}

func TestFollowExplainsAFailureAndWhatIsStillLive(t *testing.T) {
	t0 := time.Date(2026, 11, 29, 18, 0, 0, 0, time.UTC)
	old := deploy(before, Succeeded, t0, "")
	s := &script{token: "pcb_x", answers: []map[string]any{
		team("failed", old, deploy(ours, Failed, t0.Add(time.Hour), "cancelled"), old),
	}}
	outcome, out, err := follow(t, s, nil)
	if err != nil || outcome != NotLive {
		t.Fatalf("outcome %v, err %v\n%s", outcome, err, out)
	}
	for _, want := range []string{
		"✕ c0ffee1 didn't go live: the deploy failed.",
		"It said: cancelled",
		"Every step, and the one that failed: https://github.com/faithtech-pc/lamplight/actions/runs/4242/attempts/1",
		"Your previous version (aaaaaaa) is still live at " + appURL + ", so nothing is lost.",
		"gh run view 4242 --log-failed",
	} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %q in:\n%s", want, out)
		}
	}
}

func TestAStalledDeployWithNothingLiveBefore(t *testing.T) {
	t0 := time.Date(2026, 11, 29, 18, 0, 0, 0, time.UTC)
	s := &script{token: "pcb_x", answers: []map[string]any{team("failed", nil, deploy(ours, Stalled, t0, ""))}}
	outcome, out, _ := follow(t, s, nil)
	if outcome != NotLive || !strings.Contains(out, "stopped without saying how it ended") || !strings.Contains(out, "Nothing was live before") {
		t.Fatalf("outcome %v:\n%s", outcome, out)
	}
}

func TestANewerPushThatContainsTheCommitCounts(t *testing.T) {
	t0 := time.Date(2026, 11, 29, 18, 0, 0, 0, time.UTC)
	// GitHub cancelled our queued deploy when a teammate's push (on top of ours) arrived.
	s := &script{token: "pcb_x", answers: []map[string]any{
		team("deploying", nil, deploy(newer, InProgress, t0.Add(2*time.Minute), ""), deploy(ours, Failed, t0, "cancelled")),
		team("live", deploy(newer, Succeeded, t0, ""), deploy(newer, Succeeded, t0.Add(2*time.Minute), ""), deploy(ours, Failed, t0, "cancelled")),
	}}
	contains := func(_ context.Context, a, b string) bool { return a == newer && b == ours }
	outcome, out, err := follow(t, s, contains)
	if err != nil || outcome != Live {
		t.Fatalf("outcome %v, err %v\n%s", outcome, err, out)
	}
	if !strings.Contains(out, "Going live with beef222, a newer push that includes c0ffee1") || !strings.Contains(out, "✓ Live: c0ffee1 (in beef222, a newer push that includes it) is live at") {
		t.Fatalf("got:\n%s", out)
	}
}

func TestNoDeployStartsHintThenTimeOut(t *testing.T) {
	s := &script{token: "pcb_x", answers: []map[string]any{team("never_deployed", nil)}}
	outcome, out, err := follow(t, s, nil)
	if err != nil || outcome != TimedOut {
		t.Fatalf("outcome %v, err %v", outcome, err)
	}
	if strings.Count(out, "No deploy of c0ffee1 has started yet.") != 1 {
		t.Errorf("the hint once:\n%s", out)
	}
	if !strings.Contains(out, "Still not finished after 5 m. Look at the Actions tab") {
		t.Errorf("got:\n%s", out)
	}
	if s.calls > 32 {
		t.Errorf("%d requests in 5 minutes at one per 10 s", s.calls)
	}
}

func TestSignedOutStopsAtOnce(t *testing.T) {
	s := &script{token: "pcb_other", answers: []map[string]any{team("live", nil)}}
	srv := s.serve(t)
	c := &Client{HTTP: srv.Client(), Server: srv.URL, Token: "pcb_x"}
	if _, _, err := c.Fetch(context.Background()); err != ErrSignedOut {
		t.Fatalf("got %v", err)
	}
}

func TestSummary(t *testing.T) {
	now := time.Date(2026, 11, 29, 19, 0, 0, 0, time.UTC)
	decode := func(m map[string]any) *Team {
		raw, _ := json.Marshal(m)
		var tm Team
		if err := json.Unmarshal(raw, &tm); err != nil {
			t.Fatal(err)
		}
		return &tm
	}
	live := deploy(ours, Succeeded, now.Add(-4*time.Minute), "")
	if got := Summary(decode(team("live", live, live)), now); got != "Live app    "+appURL+"\nDeploy      c0ffee1 is live (3 m ago)" {
		t.Errorf("got %q", got)
	}
	if got := Summary(decode(team("never_deployed", nil)), now); !strings.Contains(got, "nothing live yet: push to main") {
		t.Errorf("got %q", got)
	}
	evil := team("live", nil)
	evil["app_url"] = "https://x.example\x1b]8;;evil\x07"
	if got := Summary(decode(evil), now); strings.ContainsAny(got, "\x1b\x07") {
		t.Errorf("control characters in %q", got)
	}
}

func TestATeammatesNewerPushIsFoundAfterOneFetch(t *testing.T) {
	t0 := time.Date(2026, 11, 29, 18, 0, 0, 0, time.UTC)
	// GitHub skipped our run: only the teammate's push (on top of ours) was deployed.
	s := &script{token: "pcb_x", answers: []map[string]any{
		team("live", deploy(newer, Succeeded, t0, ""), deploy(newer, Succeeded, t0, "")),
	}}
	fetched, known := 0, map[string]bool{ours: true}
	outcome, out, err := followWith(t, s, func(f *Follow) {
		f.Known = func(_ context.Context, sha string) bool { return known[sha] }
		f.Fetch = func(context.Context) error { fetched++; known[newer] = true; return nil }
		f.Contains = func(_ context.Context, a, b string) bool { return known[a] && a == newer && b == ours }
	})
	if err != nil || outcome != Live || fetched != 1 {
		t.Fatalf("outcome %v, err %v, fetched %d\n%s", outcome, err, fetched, out)
	}
	if !strings.Contains(out, "✓ Live: c0ffee1 (in beef222, a newer push that includes it)") {
		t.Fatalf("got:\n%s", out)
	}
}

func TestANewerPushThatCantBeRelatedGetsTheRightHint(t *testing.T) {
	// The teammate's push is deploying, and fetching doesn't help (offline from GitHub).
	s := &script{token: "pcb_x", answers: []map[string]any{
		team("deploying", nil, deploy(newer, InProgress, time.Date(2026, 11, 29, 19, 0, 0, 0, time.UTC), "")),
	}}
	fetches := 0
	_, out, _ := followWith(t, s, func(f *Follow) {
		f.Known = func(context.Context, string) bool { return false }
		f.Fetch = func(context.Context) error { fetches++; return errors.New("offline") }
		f.Contains = func(context.Context, string, string) bool { return false }
	})
	if !strings.Contains(out, "a newer push, beef222, is deploying and this computer can't tell whether it includes c0ffee1. Run git pull") {
		t.Fatalf("got:\n%s", out)
	}
	if strings.Contains(out, "Check that it was pushed to main") {
		t.Fatalf("the wrong hint:\n%s", out)
	}
	if fetches > 32 {
		t.Errorf("%d fetches in 5 minutes at one request per 10 s: at most one per request", fetches)
	}
}

func TestLiveThenANewerPushThatIncludesItFails(t *testing.T) {
	t0 := time.Date(2026, 11, 29, 18, 0, 0, 0, time.UTC)
	mine := deploy(ours, Succeeded, t0, "")
	s := &script{token: "pcb_x", answers: []map[string]any{
		team("failed", mine, deploy(newer, Failed, t0.Add(time.Minute), ""), mine),
	}}
	outcome, out, _ := follow(t, s, func(_ context.Context, a, b string) bool { return a == newer && b == ours })
	if outcome != Live {
		t.Fatalf("outcome %v:\n%s", outcome, out)
	}
	for _, want := range []string{"✓ Live: c0ffee1 is live at " + appURL, "A newer push, beef222, didn't go live, so c0ffee1 stays live."} {
		if !strings.Contains(out, want) {
			t.Errorf("missing %q in:\n%s", want, out)
		}
	}
}

// failing is a server that never answers properly.
func failing(t *testing.T, status int) *httptest.Server {
	t.Helper()
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) { w.WriteHeader(status) }))
	t.Cleanup(srv.Close)
	return srv
}

func TestAnOutageForTheWholeTimeoutIsCouldNotCheckNotAFailure(t *testing.T) {
	srv := failing(t, http.StatusBadGateway)
	clock := &fakeClock{now: time.Date(2026, 11, 29, 19, 0, 0, 0, time.UTC)}
	var out bytes.Buffer
	f := &Follow{Client: &Client{HTTP: srv.Client(), Server: srv.URL, Token: "pcb_x"}, Commit: ours,
		Every: 10 * time.Second, Timeout: 5 * time.Minute, Out: &out, Now: clock.Now, Sleep: clock.Sleep}
	outcome, _, err := f.Run(context.Background())
	if outcome != CouldNotCheck || err == nil {
		t.Fatalf("outcome %v, err %v\n%s", outcome, err, out.String())
	}
	text := out.String()
	if strings.Count(text, "Can't ask PathCreators right now") != 1 {
		t.Errorf("said once per outage:\n%s", text)
	}
	if !strings.Contains(text, "? Couldn't check whether c0ffee1 went live") || !strings.Contains(text, "This doesn't mean it failed") || strings.Contains(text, "didn't go live") {
		t.Errorf("got:\n%s", text)
	}
	if clock.now.Sub(time.Date(2026, 11, 29, 19, 0, 0, 0, time.UTC)) < 5*time.Minute {
		t.Errorf("gave up before the timeout: %s", clock.now)
	}
}

func TestAShortOutageIsRiddenOut(t *testing.T) {
	t0 := time.Date(2026, 11, 29, 18, 0, 0, 0, time.UTC)
	done := deploy(ours, Succeeded, t0, "")
	var calls int
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, _ *http.Request) {
		calls++
		if calls <= 6 { // a minute of errors: more than the old limit of four
			w.WriteHeader(http.StatusServiceUnavailable)
			return
		}
		_ = json.NewEncoder(w).Encode(team("live", done, done))
	}))
	t.Cleanup(srv.Close)
	clock := &fakeClock{now: time.Date(2026, 11, 29, 19, 0, 0, 0, time.UTC)}
	var out bytes.Buffer
	f := &Follow{Client: &Client{HTTP: srv.Client(), Server: srv.URL, Token: "pcb_x"}, Commit: ours,
		Every: 10 * time.Second, Timeout: 5 * time.Minute, Out: &out, Now: clock.Now, Sleep: clock.Sleep}
	if outcome, _, err := f.Run(context.Background()); outcome != Live || err != nil {
		t.Fatalf("outcome %v, err %v\n%s", outcome, err, out.String())
	}
}

func TestSignedOutIsCouldNotCheckAtOnce(t *testing.T) {
	srv := failing(t, http.StatusUnauthorized)
	clock := &fakeClock{now: time.Date(2026, 11, 29, 19, 0, 0, 0, time.UTC)}
	var out bytes.Buffer
	f := &Follow{Client: &Client{HTTP: srv.Client(), Server: srv.URL, Token: "pcb_x"}, Commit: ours,
		Every: 10 * time.Second, Timeout: 5 * time.Minute, Out: &out, Now: clock.Now, Sleep: clock.Sleep}
	outcome, _, err := f.Run(context.Background())
	if outcome != CouldNotCheck || !errors.Is(err, ErrSignedOut) || !strings.Contains(out.String(), "creator login") {
		t.Fatalf("outcome %v, err %v\n%s", outcome, err, out.String())
	}
}
