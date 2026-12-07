package checks

import (
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
)

func init() {
	framework.Register(designGatewayCheck{
		inspect: steps.InspectDesignMCP,
		load:    loadSession,
		address: gatewayAddress,
		probe:   probeDesign,
		now:     time.Now,
	})
}

// designGatewayCheck reports whether Claude Code is connected to PathCreators' design gateway
// (Mobbin inspiration, E10.S1, INS-05) the way "creator setup" registers it, and whether the
// gateway accepts the builder token and how many design searches the team has left.
//
// It asks GET <gateway>/design/status, which runs the same access checks as a search but
// spends nothing and never calls Mobbin:
//
//	200 -> accepted; the team's searches used, limit and left
//	401 -> the gateway doesn't accept the token
//	429 -> accepted, but not allowed right now (window closed, suspended, quota...)
//	404 -> this PathCreators has no design gateway yet (Skip)
//	503 -> design is switched off on the server (a configuration problem there)
//
// The token goes only to the gateway address checked against the server (gatewayAddress),
// never to the URL found in Claude Code's config.
type designGatewayCheck struct {
	inspect func(ctx context.Context) (steps.DesignMCPReport, error)
	load    func() session
	address func(ctx context.Context) (string, bool, error)
	probe   func(ctx context.Context, gateway, token string) (designAnswer, error)
	now     func() time.Time
}

type designAnswer struct {
	Status  int
	Code    string
	Message string
	Used    int
	Limit   int
	Left    int
	Mobbin  string
}

func (designGatewayCheck) ID() string    { return "design-gateway" }
func (designGatewayCheck) Title() string { return "Design inspiration (Mobbin)" }
func (designGatewayCheck) Order() int    { return 45 }

func (c designGatewayCheck) Run(ctx context.Context) framework.Result {
	rep, err := c.inspect(ctx)
	if err != nil {
		return framework.Result{Status: framework.Fail, Message: fmt.Sprintf("Creator can't find Claude Code's settings: %v", err), Fix: "Tell an organiser and attach: creator doctor --json"}
	}
	if rep.ReadErr != nil {
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("Claude Code's MCP servers can't be read: %v", rep.ReadErr),
			Fix:     fmt.Sprintf("Start Claude Code once to repair %s, then run creator setup.", plain(rep.File)),
		}
	}
	switch {
	case !rep.Registered:
		return framework.Result{Status: framework.Fail, Message: "Claude Code isn't connected to design inspiration yet.", Fix: `Run "creator setup".`}
	case !rep.ByCreator:
		msg := fmt.Sprintf("Claude Code's %q server doesn't get your sign-in from creator", steps.DesignServerName)
		if rep.StoredHeaders {
			msg += " (it keeps fixed headers in Claude Code's config, which may hold a token in plain text)"
		}
		return framework.Result{Status: framework.Fail, Message: msg + ".", Fix: repairFix}
	case rep.WantURL != "" && rep.URL != rep.WantURL:
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("Claude Code's design server points at %s, but the design gateway is %s.", plain(rep.URL), plain(rep.WantURL)),
			Fix:     repairFix,
		}
	}
	if rep.Legacy {
		return framework.Result{
			Status:  framework.Warn,
			Message: fmt.Sprintf("Claude Code also has the old %q server, so it connects to PathCreators twice.", steps.LegacyDesignServerName),
			Fix:     `Run "creator setup" to remove it.`,
		}
	}
	gateway, _, err := c.address(ctx)
	if err != nil {
		return framework.Result{Status: framework.Warn, Message: fmt.Sprintf("Connected in Claude Code, but Creator couldn't find the gateway to test it: %v", err), Fix: "Check your internet connection."}
	}
	s := c.load()
	if !s.signedIn(c.now()) {
		return framework.Result{Status: framework.Warn, Message: "Connected in Claude Code. It can't be tested until this computer is signed in.", Fix: `Fix the sign-in first: run "creator setup".`}
	}
	answer, err := c.probe(ctx, gateway, s.Cred.Token)
	switch {
	case err != nil:
		return framework.Result{Status: framework.Fail, Message: fmt.Sprintf("The design gateway can't be reached: %v", err), Fix: "Check your internet connection (a VPN or firewall may block it). If it keeps happening, tell an organiser."}
	case answer.Status == http.StatusNotFound:
		return framework.Result{Status: framework.Skip, Message: "This PathCreators doesn't offer design inspiration yet."}
	case answer.Status == http.StatusUnauthorized:
		return framework.Result{Status: framework.Fail, Message: "The design gateway doesn't accept your sign-in.", Fix: `Run "creator setup" (or "creator login") to sign in again.`}
	case answer.Status == http.StatusTooManyRequests:
		msg := answer.Message
		if msg == "" {
			msg = "it is refusing searches right now"
		}
		return framework.Result{Status: framework.Warn, Message: "The design gateway accepts your sign-in, but says: " + plain(msg), Fix: "Check your team page, or ask an organiser."}
	case answer.Code == "design_disabled":
		return framework.Result{Status: framework.Warn, Message: "The design gateway is switched off on the server: " + plain(answer.Message), Fix: "Nothing to do on your computer; tell an organiser."}
	case answer.Status != http.StatusOK:
		return framework.Result{Status: framework.Warn, Message: fmt.Sprintf("The design gateway answered in a way Creator didn't expect (HTTP %d).", answer.Status), Fix: "If design inspiration doesn't work in Claude Code, tell an organiser and attach: creator doctor --json"}
	case answer.Mobbin == "fake":
		return framework.Result{Status: framework.Warn, Message: "Connected, but the design gateway is serving made-up examples (a test setup), not Mobbin.", Fix: "Nothing to do on your computer; tell an organiser if this is a real event."}
	case answer.Mobbin == "not_configured":
		return framework.Result{Status: framework.Warn, Message: "Connected, but design inspiration isn't set up on the server yet (no Mobbin account).", Fix: "Nothing to do on your computer; tell an organiser."}
	case answer.Limit > 0 && answer.Left == 0:
		return framework.Result{Status: framework.Warn, Message: fmt.Sprintf("Connected, but your team has used all %d of its design searches.", answer.Limit), Fix: "Ask an organiser at the help desk if you need more."}
	}
	return framework.Result{Status: framework.OK, Message: fmt.Sprintf("Connected; your team has %d of %d design searches left.", answer.Left, answer.Limit)}
}

// probeDesign asks the design gateway's status endpoint (see designGatewayCheck).
func probeDesign(ctx context.Context, gateway, token string) (designAnswer, error) {
	ctx, cancel := context.WithTimeout(ctx, networkTimeout)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, strings.TrimRight(gateway, "/")+"/design/status", nil)
	if err != nil {
		return designAnswer{}, err
	}
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("Accept", "application/json")
	client := &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error {
		return http.ErrUseLastResponse // never follow the token somewhere else
	}}
	resp, err := client.Do(req)
	if err != nil {
		return designAnswer{}, err
	}
	defer resp.Body.Close()
	var body struct {
		Used   int    `json:"searches_used"`
		Limit  int    `json:"searches_limit"`
		Left   int    `json:"searches_left"`
		Mobbin string `json:"mobbin"`
		Error  struct {
			Message string `json:"message"`
			Code    string `json:"pathcreators_code"`
		} `json:"error"`
	}
	_ = json.NewDecoder(io.LimitReader(resp.Body, 64*1024)).Decode(&body)
	return designAnswer{
		Status: resp.StatusCode, Code: body.Error.Code, Message: body.Error.Message,
		Used: body.Used, Limit: body.Limit, Left: body.Left, Mobbin: body.Mobbin,
	}, nil
}
