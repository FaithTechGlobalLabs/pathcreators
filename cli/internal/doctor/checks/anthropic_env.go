package checks

import (
	"context"
	"fmt"
	"os"
	"strings"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
)

func init() { framework.Register(anthropicEnvCheck{getenv: os.Getenv}) }

// anthropicEnvCheck looks for settings in the shell that make Claude Code skip PathCreators:
// an Anthropic key or token (they win over the apiKeyHelper setup writes), or a switch to
// another provider (Bedrock, Vertex, Foundry). Setup can't change the shell, and a builder
// may mean to use their own account (ADR-009: Creator never restricts Claude Code's sign-in
// methods), so these are warnings with the way to undo them. Keys in Claude Code's settings
// file are the claude-settings check's.
type anthropicEnvCheck struct {
	getenv func(string) string
}

var (
	credentialVars = []string{"ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"}
	providerVars   = []string{"CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX", "CLAUDE_CODE_USE_FOUNDRY"}
)

func (anthropicEnvCheck) ID() string    { return "anthropic-credentials" }
func (anthropicEnvCheck) Title() string { return "Other AI credentials" }
func (anthropicEnvCheck) Order() int    { return 37 }

func (c anthropicEnvCheck) Run(context.Context) framework.Result {
	var found []string
	for _, name := range credentialVars {
		if c.getenv(name) != "" {
			found = append(found, name)
		}
	}
	for _, name := range providerVars {
		if v := strings.TrimSpace(c.getenv(name)); v != "" && v != "0" && !strings.EqualFold(v, "false") {
			found = append(found, name)
		}
	}
	if len(found) == 0 {
		return framework.Result{Status: framework.OK, Message: "No other Anthropic key or AI provider is set in your shell."}
	}
	verb := "is"
	if len(found) > 1 {
		verb = "are"
	}
	return framework.Result{
		Status:  framework.Warn,
		Message: fmt.Sprintf("%s %s set in your shell, so Claude Code may use that instead of PathCreators.", strings.Join(found, " and "), verb),
		Fix:     "To build with PathCreators, remove the line that sets it from your shell profile (for example ~/.zshrc or ~/.bashrc), then open a new terminal.",
	}
}
