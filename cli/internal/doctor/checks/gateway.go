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
)

func init() {
	framework.Register(gatewayCheck{
		load:    loadSession,
		address: gatewayAddress,
		probe:   probeGateway,
		now:     time.Now,
	})
}

// gatewayCheck reports whether the AI gateway answers and accepts the builder token.
//
// It asks the gateway to count tokens for a request with no body. The gateway checks the
// token (and the team, the event window, the quota) before it reads the body, and refuses an
// empty body itself, so nothing reaches an AI provider and nothing is spent:
//
//	400 invalid request  -> reachable, token accepted
//	401                  -> the gateway doesn't accept the token
//	429 + a message      -> accepted, but not allowed right now (window closed, quota...)
//
// The token goes only to the gateway address checked against the server (gatewayAddress).
type gatewayCheck struct {
	load    func() session
	address func(ctx context.Context) (string, bool, error)
	probe   func(ctx context.Context, gateway, token string) (probeAnswer, error)
	now     func() time.Time
}

// probeAnswer is the gateway's answer to the probe.
type probeAnswer struct {
	Status  int
	Code    string // the gateway's pathcreators_code, when it sent one
	Message string
}

func (gatewayCheck) ID() string    { return "gateway" }
func (gatewayCheck) Title() string { return "AI gateway" }
func (gatewayCheck) Order() int    { return 40 }

func (c gatewayCheck) Run(ctx context.Context) framework.Result {
	gateway, override, err := c.address(ctx)
	if err != nil {
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("Creator couldn't find the AI gateway: %v", err),
			Fix:     "Check your internet connection. If PathCreators is reachable and this keeps happening, tell an organiser.",
		}
	}
	where := plain(gateway)
	if override {
		where += " (your local override)"
	}
	s := c.load()
	if !s.signedIn(c.now()) {
		return framework.Result{
			Status:  framework.Warn,
			Message: fmt.Sprintf("The gateway is %s. It can't be tested until this computer is signed in.", where),
			Fix:     `Fix the sign-in first: run "creator setup".`,
		}
	}
	answer, err := c.probe(ctx, gateway, s.Cred.Token)
	switch {
	case err != nil:
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("The AI gateway at %s can't be reached: %v", where, err),
			Fix:     "Check your internet connection (a VPN or firewall may block it). If it keeps happening, tell an organiser.",
		}
	case answer.Status == http.StatusUnauthorized:
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("The AI gateway at %s doesn't accept your sign-in.", where),
			Fix:     `Run "creator setup" (or "creator login") to sign in again.`,
		}
	case answer.Status == http.StatusTooManyRequests:
		msg := answer.Message
		if msg == "" {
			msg = "the gateway is refusing requests right now"
		}
		return framework.Result{
			Status:  framework.Warn,
			Message: fmt.Sprintf("The AI gateway at %s accepts your sign-in, but says: %s", where, plain(msg)),
			Fix:     "Usually this is the event's AI window being closed or your team's quota being used up. Check your team page, or ask an organiser.",
		}
	case answer.Status == http.StatusBadRequest:
		return framework.Result{Status: framework.OK, Message: fmt.Sprintf("Reachable at %s, and it accepts your sign-in.", where)}
	}
	return framework.Result{
		Status:  framework.Warn,
		Message: fmt.Sprintf("The AI gateway at %s answered in a way Creator didn't expect (HTTP %d).", where, answer.Status),
		Fix:     "If Claude Code doesn't work, tell an organiser and attach: creator doctor --json",
	}
}

// probeGateway sends the empty count-tokens request (see gatewayCheck).
func probeGateway(ctx context.Context, gateway, token string) (probeAnswer, error) {
	ctx, cancel := context.WithTimeout(ctx, networkTimeout)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, strings.TrimRight(gateway, "/")+"/v1/messages/count_tokens", http.NoBody)
	if err != nil {
		return probeAnswer{}, err
	}
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("anthropic-version", "2023-06-01")
	client := &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error {
		return http.ErrUseLastResponse // never follow the token somewhere else
	}}
	resp, err := client.Do(req)
	if err != nil {
		return probeAnswer{}, err
	}
	defer resp.Body.Close()
	var body struct {
		Error struct {
			Message string `json:"message"`
			Code    string `json:"pathcreators_code"`
		} `json:"error"`
	}
	_ = json.NewDecoder(io.LimitReader(resp.Body, 64*1024)).Decode(&body)
	return probeAnswer{Status: resp.StatusCode, Code: body.Error.Code, Message: body.Error.Message}, nil
}
