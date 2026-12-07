package checks

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"math"
	"net/http"
	"strings"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
)

func init() {
	framework.Register(quotaCheck{load: loadSession, address: gatewayAddress, fetch: fetchQuota, now: time.Now})
}

// quotaEndpoints are where Creator looks for the team's AI quota, in order: "server" paths
// on the PathCreators server, "gateway" paths on the AI gateway, both with the builder token.
// The quota API is E06.S3's: when it settles on a path, it goes first here. Until a server
// offers one, the check reports SKIP (a 404 or 405 everywhere).
var quotaEndpoints = []struct{ base, path string }{
	{"server", "/api/creator/quota"},
	{"gateway", "/pc/status"},
}

// quotaCheck reports how much of the team's AI quota is used, when the server says.
type quotaCheck struct {
	load    func() session
	address func(ctx context.Context) (string, bool, error)
	fetch   func(ctx context.Context, url, token string) (int, []byte, error)
	now     func() time.Time
}

func (quotaCheck) ID() string    { return "quota" }
func (quotaCheck) Title() string { return "Team AI quota" }
func (quotaCheck) Order() int    { return 50 }

// quotaAnswer accepts the shapes a quota endpoint is likely to use: a percentage
// (budget_used_pct, as the E02.S1 status line spike served, used_pct, percent_used) or
// used and limit, at the top level or under "quota", with an optional state and message.
type quotaAnswer struct {
	BudgetUsedPct *float64     `json:"budget_used_pct"`
	UsedPct       *float64     `json:"used_pct"`
	PercentUsed   *float64     `json:"percent_used"`
	Used          *float64     `json:"used"`
	Limit         *float64     `json:"limit"`
	State         string       `json:"state"`
	Message       string       `json:"message"`
	Quota         *quotaAnswer `json:"quota"`
}

func (a quotaAnswer) percent() (float64, bool) {
	for _, p := range []*float64{a.BudgetUsedPct, a.UsedPct, a.PercentUsed} {
		if p != nil && !math.IsNaN(*p) {
			return *p, true
		}
	}
	if a.Used != nil && a.Limit != nil && *a.Limit > 0 {
		return 100 * *a.Used / *a.Limit, true
	}
	if a.Quota != nil {
		return a.Quota.percent()
	}
	return 0, false
}

func (c quotaCheck) Run(ctx context.Context) framework.Result {
	s := c.load()
	if !s.signedIn(c.now()) {
		return framework.Result{Status: framework.Skip, Message: "Not checked: this computer isn't signed in (see the sign-in line)."}
	}
	var gateway string
	reached := false
	for _, ep := range quotaEndpoints {
		base := s.Server
		if ep.base == "gateway" {
			if gateway == "" {
				g, _, err := c.address(ctx)
				if err != nil {
					continue
				}
				gateway = g
			}
			base = gateway
		}
		status, body, err := c.fetch(ctx, strings.TrimRight(base, "/")+ep.path, s.Cred.Token)
		if err != nil {
			continue
		}
		reached = true
		switch {
		case status == http.StatusNotFound || status == http.StatusMethodNotAllowed:
			continue // not offered here
		case status == http.StatusUnauthorized:
			return framework.Result{Status: framework.Warn, Message: "Not checked: PathCreators doesn't accept your sign-in (see the sign-in line).", Fix: `Run "creator setup" to sign in again.`}
		case status != http.StatusOK:
			return framework.Result{Status: framework.Warn, Message: fmt.Sprintf("PathCreators couldn't say how much AI quota your team has left (HTTP %d).", status), Fix: "Try again in a minute. Your team page also shows it."}
		}
		var a quotaAnswer
		if json.Unmarshal(body, &a) != nil {
			return framework.Result{Status: framework.Warn, Message: "PathCreators sent a quota answer Creator doesn't understand.", Fix: "Your team page shows your team's AI quota."}
		}
		if a.State != "" && a.State != "ok" {
			msg := a.Message
			if msg == "" {
				msg = a.State
			}
			return framework.Result{Status: framework.Warn, Message: "AI access: " + plain(msg), Fix: "Check your team page, or ask an organiser."}
		}
		pct, ok := a.percent()
		if !ok {
			return framework.Result{Status: framework.Warn, Message: "PathCreators sent a quota answer without a figure.", Fix: "Your team page shows your team's AI quota."}
		}
		switch {
		case pct >= 100:
			return framework.Result{Status: framework.Fail, Message: fmt.Sprintf("Your team has used all of its AI quota (%.0f%%). Claude Code will say \"team quota reached\".", pct), Fix: "Ask an organiser whether your team can get more."}
		case pct >= 80:
			return framework.Result{Status: framework.Warn, Message: fmt.Sprintf("Your team has used %.0f%% of its AI quota.", pct), Fix: "Agree with your team how to use what is left; ask an organiser if you need more."}
		}
		return framework.Result{Status: framework.OK, Message: fmt.Sprintf("Your team has used %.0f%% of its AI quota.", pct)}
	}
	if !reached {
		return framework.Result{Status: framework.Warn, Message: "PathCreators couldn't be reached to check your team's AI quota.", Fix: "Check your internet connection, then run creator doctor again."}
	}
	return framework.Result{Status: framework.Skip, Message: "This PathCreators server doesn't report quotas to Creator yet. Your team page shows your team's AI use."}
}

func fetchQuota(ctx context.Context, url, token string) (int, []byte, error) {
	ctx, cancel := context.WithTimeout(ctx, networkTimeout)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return 0, nil, err
	}
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("Accept", "application/json")
	client := &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	resp, err := client.Do(req)
	if err != nil {
		return 0, nil, err
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, 64*1024))
	return resp.StatusCode, body, err
}
