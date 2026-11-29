// Package deploys reads the team's deploys from PathCreators and follows one until it is live
// (E10.S4, CRT-03, CRT-04).
//
// When a builder asks Claude to put a change live ("commit and push my changes"; there is no
// /ship command), the FaithTech skill commits, pushes to main, and runs
//
//	creator deploy-status --wait
//
// which follows the deploy of the pushed commit until it is live, or says why it isn't, in
// words Claude can pass on. It reads GET /api/creator/deploys (builder token): the team page's
// view of the deploys (E07.S4). The PathCreators MCP server (E10.S2) serves the same answer to
// Claude as a tool; this package stays the way the terminal, and the skill without that MCP
// server, follow a deploy.
package deploys

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"regexp"
	"strings"
	"time"
)

// Path is the endpoint on the PathCreators server.
const Path = "/api/creator/deploys"

const maxBody = 256 << 10

// Deploy is one deploy of the team's app: one GitHub Actions run of the deploy workflow.
type Deploy struct {
	ID         string     `json:"id"`
	CommitSHA  string     `json:"commit_sha"`
	ShortSHA   string     `json:"short_sha"`
	Status     string     `json:"status"` // in_progress, succeeded, failed, stalled
	StartedAt  time.Time  `json:"started_at"`
	FinishedAt *time.Time `json:"finished_at"`
	LogURL     string     `json:"log_url"`
	Actor      *string    `json:"actor"`
	Message    *string    `json:"message"`
}

// Deploy statuses.
const (
	InProgress = "in_progress"
	Succeeded  = "succeeded"
	Failed     = "failed"
	Stalled    = "stalled" // started, and never said how it ended
)

// Team is the answer of GET /api/creator/deploys.
type Team struct {
	TeamID string   `json:"team_id"`
	State  string   `json:"state"` // no_address, never_deployed, deploying, live, failed
	AppURL *string  `json:"app_url"`
	Live   *Deploy  `json:"live"`
	Latest *Deploy  `json:"latest"`
	Recent []Deploy `json:"recent"`
}

// URL is the app's address, or "".
func (t *Team) URL() string {
	if t.AppURL == nil {
		return ""
	}
	return clean(*t.AppURL)
}

// ErrSignedOut means the server didn't accept the builder token.
var ErrSignedOut = errors.New("your sign-in isn't valid any more (it expired, or your team changed). Run: creator login")

// Client asks one PathCreators server, as one builder.
type Client struct {
	HTTP      *http.Client
	Server    string
	Token     string
	UserAgent string
}

// Fetch asks for the team's deploys once.
func (c *Client) Fetch(ctx context.Context) (*Team, []byte, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, strings.TrimRight(c.Server, "/")+Path, nil)
	if err != nil {
		return nil, nil, err
	}
	req.Header.Set("Authorization", "Bearer "+c.Token)
	req.Header.Set("Accept", "application/json")
	if c.UserAgent != "" {
		req.Header.Set("User-Agent", c.UserAgent)
	}
	resp, err := c.HTTP.Do(req)
	if err != nil {
		return nil, nil, fmt.Errorf("couldn't reach PathCreators at %s", c.Server)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, maxBody))
	if err != nil {
		return nil, nil, fmt.Errorf("couldn't read PathCreators' answer: %w", err)
	}
	switch {
	case resp.StatusCode == http.StatusUnauthorized:
		return nil, nil, ErrSignedOut
	case resp.StatusCode == http.StatusNotFound:
		return nil, nil, errors.New("PathCreators doesn't show you a team for this sign-in. Run: creator login")
	case resp.StatusCode != http.StatusOK:
		return nil, nil, fmt.Errorf("PathCreators answered %s; try again in a minute", resp.Status)
	}
	var team Team
	if err := json.Unmarshal(body, &team); err != nil {
		return nil, nil, errors.New("PathCreators sent an answer Creator doesn't understand")
	}
	return &team, body, nil
}

// Outcome is how following a deploy ended.
type Outcome int

// Outcomes.
const (
	Live          Outcome = iota // the commit is live
	NotLive                      // its deploy failed or stopped
	TimedOut                     // still not finished when the time ran out
	CouldNotCheck                // PathCreators couldn't be asked (network, sign-in): nothing is known
)

// Follow watches the deploys until commit's deploy has finished, printing a line each time
// something changes. A newer deploy of a commit that contains commit counts as its deploy:
// when several pushes queue up, GitHub deploys only the newest. Contains answers that from the
// local repository; when a deploy's commit isn't there yet (a teammate pushed on top), Fetch
// brings main up to date, at most once per request to PathCreators.
type Follow struct {
	Client   *Client
	Commit   string
	Every    time.Duration // between requests
	Timeout  time.Duration // for the deploy, and for PathCreators to answer again
	Out      io.Writer
	Now      func() time.Time
	Sleep    func(ctx context.Context, d time.Duration) error
	Contains func(ctx context.Context, newer, commit string) bool
	Known    func(ctx context.Context, sha string) bool // the local repository has sha
	Fetch    func(ctx context.Context) error            // git fetch origin main, bounded
	// NotStartedHint: how long without a deploy of the commit before saying where to look.
	NotStartedHint time.Duration
}

// Run follows the deploy. It returns how it ended, the last answer it got, and the error that
// stopped it when PathCreators couldn't be asked.
func (f *Follow) Run(ctx context.Context) (Outcome, *Team, error) {
	short := shortSHA(f.Commit)
	started := f.Now()
	fmt.Fprintf(f.Out, "Following the deploy of %s.\n", short)
	var last *Team
	var lastErr error
	said, hinted, unreachable := "", false, false
	for {
		team, _, err := f.Client.Fetch(ctx)
		switch {
		case errors.Is(err, ErrSignedOut):
			fmt.Fprintln(f.Out, couldNotCheck(short, err))
			return CouldNotCheck, last, err
		case err != nil:
			lastErr = err
			if !unreachable {
				fmt.Fprintf(f.Out, "Can't ask PathCreators right now (%v); still trying.\n", err)
				unreachable = true
			}
		default:
			lastErr, unreachable, last = nil, false, team
			d := f.deployOf(ctx, team) // fetches main at most once
			if outcome, done := f.decide(ctx, team, d, short); done {
				return outcome, team, nil
			}
			line := waitingLine(short, d)
			if line != said {
				fmt.Fprintln(f.Out, line)
				said = line
			}
			if d == nil && !hinted && f.NotStartedHint > 0 && f.Now().Sub(started) >= f.NotStartedHint {
				fmt.Fprintln(f.Out, notStartedHint(short, team, started))
				hinted = true
			}
		}
		if f.Now().Sub(started) >= f.Timeout {
			if lastErr != nil {
				fmt.Fprintln(f.Out, couldNotCheck(short, lastErr))
				return CouldNotCheck, last, lastErr
			}
			msg := fmt.Sprintf("Still not finished after %s.", roundDuration(f.Timeout))
			if d := f.deployOf(ctx, last); d != nil && d.LogURL != "" {
				msg += " See where it is: " + clean(d.LogURL)
			} else {
				msg += " Look at the Actions tab of your repository on GitHub."
			}
			fmt.Fprintln(f.Out, msg)
			return TimedOut, last, nil
		}
		if err := f.Sleep(ctx, f.Every); err != nil {
			return CouldNotCheck, last, err
		}
	}
}

// decide prints the end and reports it, once commit is live or its deploy has failed.
func (f *Follow) decide(ctx context.Context, team *Team, d *Deploy, short string) (Outcome, bool) {
	// What the address serves includes commit: it is live, whatever newer pushes are doing.
	if team.Live != nil && f.relevant(ctx, team.Live) {
		fmt.Fprintln(f.Out, LiveLine(team, team.Live, f.Commit))
		if d != nil && d.ID != team.Live.ID {
			switch d.Status {
			case Failed, Stalled:
				fmt.Fprintf(f.Out, "  A newer push, %s, didn't go live, so %s stays live. Every step of it: %s\n", clean(d.ShortSHA), short, clean(d.LogURL))
			case InProgress:
				fmt.Fprintf(f.Out, "  A newer push, %s, is going live now.\n", clean(d.ShortSHA))
			}
		}
		return Live, true
	}
	if d == nil {
		return 0, false
	}
	switch d.Status {
	case Succeeded: // went live, and a newer push without it has replaced it since
		fmt.Fprintln(f.Out, LiveLine(team, d, f.Commit))
		return Live, true
	case Failed, Stalled:
		fmt.Fprintln(f.Out, Explain(team, d))
		return NotLive, true
	}
	return 0, false
}

func couldNotCheck(short string, err error) string {
	return fmt.Sprintf("? Couldn't check whether %s went live: %v. This doesn't mean it failed: it may be live already. Try again in a minute: creator deploy-status --wait --commit %s", short, err, short)
}

func notStartedHint(short string, team *Team, started time.Time) string {
	if l := team.Latest; l != nil && !l.StartedAt.Before(started.Add(-5*time.Minute)) {
		return fmt.Sprintf("No deploy of %s has started, but a newer push, %s, is deploying and this computer can't tell whether it includes %s. Run git pull, then creator deploy-status.", short, clean(l.ShortSHA), short)
	}
	return fmt.Sprintf("No deploy of %s has started yet. Check that it was pushed to main (git status says \"up to date with 'origin/main'\"), and look at the Actions tab of your repository on GitHub.", short)
}

// relevant: d deploys commit, or a newer commit that contains it.
func (f *Follow) relevant(ctx context.Context, d *Deploy) bool {
	if strings.HasPrefix(strings.ToLower(d.CommitSHA), strings.ToLower(f.Commit)) {
		return true
	}
	return f.Contains != nil && f.Contains(ctx, d.CommitSHA, f.Commit)
}

// deployOf is the newest deploy of commit, or of a newer commit that contains it (GitHub
// cancels a queued deploy when a newer push arrives, and the newer one carries the change).
// If none matches and a deploy's commit isn't on this computer, main is fetched once and the
// deploys are looked at again.
func (f *Follow) deployOf(ctx context.Context, team *Team) *Deploy {
	if team == nil {
		return nil
	}
	find := func() *Deploy {
		for i := range team.Recent { // newest first
			if f.relevant(ctx, &team.Recent[i]) {
				return &team.Recent[i]
			}
		}
		return nil
	}
	if d := find(); d != nil || f.Fetch == nil || f.Known == nil {
		return d
	}
	for i := range team.Recent {
		if !f.Known(ctx, team.Recent[i].CommitSHA) {
			if f.Fetch(ctx) == nil {
				return find()
			}
			break
		}
	}
	return nil
}

func waitingLine(short string, d *Deploy) string {
	if d == nil {
		return fmt.Sprintf("Waiting for the deploy of %s to start…", short)
	}
	if !strings.HasPrefix(strings.ToLower(d.CommitSHA), strings.ToLower(short)) {
		return fmt.Sprintf("Going live with %s, a newer push that includes %s: checking for passwords and keys, building and starting your app…", d.ShortSHA, short)
	}
	return fmt.Sprintf("Going live: checking %s for passwords and keys, building and starting your app…", short)
}

// LiveLine is what the builder reads when their change (commit) is live through d: its own
// deploy, or a newer push that contains it.
func LiveLine(team *Team, d *Deploy, commit string) string {
	what := shortSHA(commit)
	if !strings.HasPrefix(strings.ToLower(d.CommitSHA), strings.ToLower(commit)) {
		what = fmt.Sprintf("%s (in %s, a newer push that includes it)", shortSHA(commit), clean(d.ShortSHA))
	}
	if url := team.URL(); url != "" {
		return fmt.Sprintf("✓ Live: %s is live at %s", what, url)
	}
	return fmt.Sprintf("✓ Live: %s is live.", what)
}

var runID = regexp.MustCompile(`/actions/runs/(\d+)`)

// Explain says why a deploy didn't go live, what is live instead, and where to see the
// failed step: the builder (and Claude) get everything PathCreators knows.
func Explain(team *Team, d *Deploy) string {
	var b strings.Builder
	what := "the deploy failed"
	if d.Status == Stalled {
		what = "the deploy stopped without saying how it ended (it may have been cancelled, or lost its connection)"
	}
	fmt.Fprintf(&b, "✕ %s didn't go live: %s.\n", clean(d.ShortSHA), what)
	if d.Message != nil && strings.TrimSpace(*d.Message) != "" {
		fmt.Fprintf(&b, "  It said: %s\n", clean(*d.Message))
	}
	if d.LogURL != "" {
		fmt.Fprintf(&b, "  Every step, and the one that failed: %s\n", clean(d.LogURL))
	}
	switch {
	case team.Live != nil && team.URL() != "":
		fmt.Fprintf(&b, "  Your previous version (%s) is still live at %s, so nothing is lost.\n", clean(team.Live.ShortSHA), team.URL())
	case team.Live != nil:
		fmt.Fprintf(&b, "  Your previous version (%s) is still live, so nothing is lost.\n", clean(team.Live.ShortSHA))
	default:
		b.WriteString("  Nothing was live before, so nobody sees a broken app.\n")
	}
	if m := runID.FindStringSubmatch(d.LogURL); m != nil {
		fmt.Fprintf(&b, "  To read the failed step here: gh run view %s --log-failed (needs the GitHub CLI, signed in).", m[1])
	} else {
		b.WriteString("  To read the failed step: open the repository's Actions tab on GitHub.")
	}
	return b.String()
}

// Summary is the one-off answer: the address, and the latest deploy in plain words.
func Summary(team *Team, now time.Time) string {
	var b strings.Builder
	if url := team.URL(); url != "" {
		fmt.Fprintf(&b, "Live app    %s\n", url)
	} else {
		b.WriteString("Live app    not set up yet (your team's hosting space is still being made)\n")
	}
	d := team.Latest
	switch {
	case d == nil && team.URL() != "":
		b.WriteString("Deploy      nothing live yet: push to main to put it live\n")
	case d == nil:
	case d.Status == Succeeded:
		fmt.Fprintf(&b, "Deploy      %s is live (%s)\n", clean(d.ShortSHA), ago(d.FinishedAt, now))
	case d.Status == InProgress:
		fmt.Fprintf(&b, "Deploy      %s is going live (started %s ago)\n", clean(d.ShortSHA), roundDuration(now.Sub(d.StartedAt)))
	default:
		b.WriteString(Explain(team, d) + "\n")
	}
	return strings.TrimRight(b.String(), "\n")
}

func ago(t *time.Time, now time.Time) string {
	if t == nil {
		return "just now"
	}
	return roundDuration(now.Sub(*t)) + " ago"
}

// roundDuration says d in the voice guide's way: "45 s", "3 m", "1 h 5 m".
func roundDuration(d time.Duration) string {
	switch {
	case d < time.Minute:
		return fmt.Sprintf("%d s", max(0, int(d/time.Second)))
	case d < time.Hour:
		return fmt.Sprintf("%d m", int(d/time.Minute))
	default:
		return fmt.Sprintf("%d h %d m", int(d/time.Hour), int(d%time.Hour/time.Minute))
	}
}

func shortSHA(sha string) string {
	if len(sha) > 7 {
		return sha[:7]
	}
	return sha
}

// clean drops control characters, so nothing from the server can move the cursor or recolour
// the builder's terminal.
func clean(s string) string {
	return strings.Map(func(r rune) rune {
		if r < 0x20 || r == 0x7f || (r >= 0x80 && r < 0xa0) {
			return -1
		}
		return r
	}, s)
}
