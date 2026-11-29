package launch

// Starting the official Claude Code (CRT-01): FaithTech configuration goes in through
// supported extension points only (ADR-009):
//
//   - --plugin-dir: the FaithTech plugin at the event's pinned version (output styles, session
//     hooks, skills, /team-status, /help-me);
//   - --settings: a session-only settings file, so the builder's own ~/.claude files are not
//     touched: apiKeyHelper (creator token), the gateway address, the status line, the output
//     style for the builder's skill level, a welcome announcement and spinner tips.
//
// No managed settings, nothing that restricts Claude Code's own sign-in methods: /login stays
// available, and Claude Code's own header (with its name and version) is shown as usual.

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// SessionSettingsFile is the session-only settings file in the cache folder.
const SessionSettingsFile = "session-settings.json"

// Output styles in the plugin (CRT-05): the default for new builders, and a terse one.
const (
	StyleNew         = "faithtech:FaithTech"
	StyleExperienced = "faithtech:FaithTech Experienced"
)

// SessionSettings is the settings Creator passes to Claude Code for one session.
func SessionSettings(exe, gateway string, st *Status) map[string]any {
	style := StyleNew
	if st != nil && st.Experienced() {
		style = StyleExperienced
	}
	welcome := "Welcome to PathCreators. Before you build: who is this for, and why does it matter to them?"
	if st != nil && st.BuilderName != "" {
		welcome = fmt.Sprintf("Welcome, %s. Team %s is building tonight. Before you build: who is this for, and why does it matter to them?", firstName(st.BuilderName), st.Team.Name)
	}
	creator := shellQuote(exe)
	s := map[string]any{
		"apiKeyHelper": creator + " token",
		"statusLine": map[string]any{
			"type":            "command",
			"command":         creator + " statusline",
			"padding":         0,
			"refreshInterval": 30,
		},
		"outputStyle":          style,
		"companyAnnouncements": []string{welcome},
		"spinnerTipsOverride": map[string]any{"tips": []map[string]string{
			{"id": "pc-team-status", "text": "Type /team-status to see your AI budget and time left tonight."},
			{"id": "pc-help-me", "text": "Stuck? Type /help-me to reach a person on the event team."},
			{"id": "pc-purpose", "text": "Who is this for, and why does it matter to them?"},
		}},
		"env": map[string]string{
			"PATHCREATORS_SESSION": "creator",
		},
	}
	if gateway != "" {
		s["env"].(map[string]string)["ANTHROPIC_BASE_URL"] = gateway
	}
	return s
}

// WriteSessionSettings writes the session settings into the cache folder (0600) and returns
// the file's path.
func WriteSessionSettings(cacheDir string, settings map[string]any) (string, error) {
	if err := os.MkdirAll(cacheDir, 0o700); err != nil {
		return "", err
	}
	data, err := json.MarshalIndent(settings, "", "  ")
	if err != nil {
		return "", err
	}
	path := filepath.Join(cacheDir, SessionSettingsFile)
	return path, writeAtomic(path, append(data, '\n'), 0o600)
}

// ClaudeArgs is the command line for claude (without the program name).
func ClaudeArgs(p *Plan, settingsFile string, extra []string) []string {
	args := []string{}
	if p.PluginDir != "" {
		args = append(args, "--plugin-dir", p.PluginDir)
	}
	args = append(args, "--settings", settingsFile)
	return append(args, extra...)
}

func firstName(name string) string {
	if f := strings.Fields(name); len(f) > 0 {
		return f[0]
	}
	return name
}

// shellQuote quotes a path for the shell Claude Code runs commands in: plain if safe,
// otherwise single-quoted (sh) or double-quoted (Windows).
func shellQuote(s string) string {
	if s != "" && !strings.ContainsAny(s, " \t\"'$`\\&|;<>()*?[]{}!#~%^") {
		return s
	}
	if isWindows() {
		return `"` + s + `"`
	}
	return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'"
}
