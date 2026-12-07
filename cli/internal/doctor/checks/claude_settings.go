package checks

import (
	"context"
	"fmt"
	"net/url"
	"strings"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/setup/steps"
)

func init() {
	framework.Register(claudeSettingsCheck{inspect: steps.InspectClaudeSettings})
}

// claudeSettingsCheck reports whether Claude Code's settings point at the PathCreators AI
// gateway the way "creator setup" left them: apiKeyHelper runs this creator's "token", and
// env.ANTHROPIC_BASE_URL is the gateway the server names. It lists every drift it finds;
// "creator setup" repairs them all. It never prints the apiKeyHelper of another program
// (it could hold a key).
type claudeSettingsCheck struct {
	inspect func(ctx context.Context) (steps.ClaudeSettingsReport, error)
}

func (claudeSettingsCheck) ID() string    { return "claude-settings" }
func (claudeSettingsCheck) Title() string { return "Claude Code settings" }
func (claudeSettingsCheck) Order() int    { return 35 }

const repairFix = `Run "creator setup" to repair it (it shows the change and asks first).`

func (c claudeSettingsCheck) Run(ctx context.Context) framework.Result {
	rep, err := c.inspect(ctx)
	if err != nil {
		return framework.Result{Status: framework.Fail, Message: fmt.Sprintf("Creator can't find Claude Code's settings: %v", err), Fix: "Tell an organiser and attach: creator doctor --json"}
	}
	if rep.ReadErr != nil {
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("Claude Code's settings can't be read: %v", rep.ReadErr),
			Fix:     fmt.Sprintf("Fix the mistake in %s (or move the file away), then run creator setup.", plain(rep.File)),
		}
	}
	if !rep.Exists {
		return framework.Result{Status: framework.Fail, Message: fmt.Sprintf("Claude Code isn't set up for PathCreators yet (no %s).", plain(rep.File)), Fix: `Run "creator setup".`}
	}

	var problems []string
	switch {
	case rep.Helper == "":
		problems = append(problems, "apiKeyHelper is missing, so Claude Code has no PathCreators sign-in to send")
	case !rep.HelperIsCreator:
		problems = append(problems, "apiKeyHelper runs another program, not creator, so Claude Code won't send your PathCreators sign-in")
	case rep.WantHelper != "" && rep.Helper != rep.WantHelper:
		problems = append(problems, fmt.Sprintf("apiKeyHelper runs a creator that isn't this one (%s); if creator moved, Claude Code can't get your sign-in", shownHelper(rep.Helper)))
	}
	switch {
	case rep.BaseURL == "":
		problems = append(problems, "env.ANTHROPIC_BASE_URL is missing, so Claude Code would not use the PathCreators gateway")
	case rep.WantBaseURL != "" && strings.TrimRight(rep.BaseURL, "/") != rep.WantBaseURL:
		problems = append(problems, fmt.Sprintf("env.ANTHROPIC_BASE_URL is %s, not the PathCreators gateway %s", shown(rep.BaseURL), rep.WantBaseURL))
	}
	for _, key := range rep.Overriding {
		problems = append(problems, fmt.Sprintf("%s is in the settings and wins over your PathCreators sign-in", key))
	}
	if len(problems) > 0 {
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("In %s: %s.", plain(rep.File), strings.Join(problems, "; ")),
			Fix:     repairFix,
		}
	}
	if rep.WantBaseURL == "" {
		return framework.Result{
			Status:  framework.Warn,
			Message: fmt.Sprintf("Claude Code uses %s, but Creator couldn't confirm that is the PathCreators gateway: %v", shown(rep.BaseURL), rep.GatewayErr),
			Fix:     "Check your internet connection, then run creator doctor again.",
		}
	}
	msg := fmt.Sprintf("Claude Code gets your sign-in from creator and uses the PathCreators gateway (%s).", plain(rep.WantBaseURL))
	if rep.WantFrom == "record" {
		msg += " (Checked against setup's record: PathCreators couldn't be reached.)"
	}
	return framework.Result{Status: framework.OK, Message: msg}
}

// shown is an address from the settings file as it is safe to print: a user name or
// password, a query string and a fragment (any of which can carry a key) are hidden, and
// control characters are dropped.
func shown(raw string) string {
	if u, err := url.Parse(raw); err == nil {
		hideUser := u.User != nil
		hideQuery := u.RawQuery != "" || u.ForceQuery
		hideFragment := u.Fragment != ""
		u.User, u.RawQuery, u.ForceQuery, u.Fragment, u.RawFragment = nil, "", false, "", ""
		raw = u.String()
		if hideUser {
			raw = strings.Replace(raw, "://", "://***@", 1)
		}
		if hideQuery {
			raw += "?***"
		}
		if hideFragment {
			raw += "#***"
		}
	}
	return plain(raw)
}

// shownHelper is a creator apiKeyHelper as it is safe to print: the program and "token",
// with anything after "token" hidden (it isn't what setup writes, and could hold a secret).
func shownHelper(helper string) string {
	if i := strings.Index(helper, " token"); i >= 0 {
		rest := strings.TrimSpace(helper[i+len(" token"):])
		helper = helper[:i+len(" token")]
		if rest != "" {
			helper += " ***"
		}
	}
	return plain(helper)
}
