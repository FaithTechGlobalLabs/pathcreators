package steps

// What "creator doctor" and "creator uninstall" need from the Claude Code settings step:
//
//   - InspectClaudeSettings: what Claude Code's settings hold now, next to what setup would
//     write, so doctor can say exactly what drifted (it only reads);
//   - Gateway: the AI gateway address, checked against the server (gateway.go), for checks
//     that send the builder token there. Never the address found in settings.json: that file
//     can be edited by anything, and the token must only go where the server says;
//   - claudeSettings.Remove: uninstall's clean-up when setup's record is missing or damaged.

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"

	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
)

// ClaudeSettingsReport describes Claude Code's user settings as they are now.
type ClaudeSettingsReport struct {
	// File is the settings file ($CLAUDE_CONFIG_DIR/settings.json, usually ~/.claude/settings.json).
	File string
	// Exists is false when there is no settings file.
	Exists bool
	// ReadErr is set when the file can't be read or isn't a JSON object.
	ReadErr error

	// Helper is the apiKeyHelper now ("" when there is none).
	Helper string
	// HelperIsCreator: Helper runs a creator's "token" command (maybe another copy).
	HelperIsCreator bool
	// WantHelper is what setup writes: this creator's "token" command ("" if unknown).
	WantHelper string

	// BaseURL is env.ANTHROPIC_BASE_URL now ("" when there is none).
	BaseURL string
	// WantBaseURL is the gateway setup writes ("" when it can't be found: see GatewayErr).
	WantBaseURL string
	// WantFrom says where WantBaseURL came from: "server", "override" or, when the server
	// can't be reached, "record" (what setup wrote last time).
	WantFrom string
	// GatewayErr says why the server couldn't tell us the gateway, when it couldn't.
	GatewayErr error

	// Overriding lists keys in the settings' "env" that win over apiKeyHelper
	// (env.ANTHROPIC_AUTH_TOKEN, env.ANTHROPIC_API_KEY).
	Overriding []string
}

// InspectClaudeSettings reads Claude Code's settings and works out what setup would write.
// It changes nothing. The error is set only when this computer's folders can't be found.
func InspectClaudeSettings(ctx context.Context) (ClaudeSettingsReport, error) {
	s := &claudeSettings{}
	return s.inspect(ctx)
}

func (s *claudeSettings) inspect(ctx context.Context) (ClaudeSettingsReport, error) {
	m, err := s.machine()
	if err != nil {
		return ClaudeSettingsReport{}, err
	}
	rep := ClaudeSettingsReport{File: s.file(m)}
	if exe, _, err := creatorPath(m); err == nil {
		rep.WantHelper = quoteArg(exe, m.goos) + " token"
	}
	find := s.gateway
	if find == nil {
		find = findGateway
	}
	if target, err := find(ctx, m); err == nil {
		rep.WantBaseURL, rep.WantFrom = target.url, "server"
		if target.override {
			rep.WantFrom = "override"
		}
	} else {
		rep.GatewayErr = err
		var rec settingsRecord
		if found, _ := loadRecord(m.creatorDir, settingsStepID, &rec); found {
			var wrote string
			if c, ok := rec.Changes[keyBaseURL]; ok && !c.Removed && json.Unmarshal(c.Wrote, &wrote) == nil {
				rep.WantBaseURL, rep.WantFrom = wrote, "record"
			}
		}
	}

	settings, existed, err := readSettings(rep.File)
	rep.Exists = existed
	if err != nil {
		rep.ReadErr = err
		return rep, nil
	}
	if raw, ok := settings.get(keyHelper); ok {
		if json.Unmarshal(raw, &rep.Helper) != nil {
			rep.Helper = string(raw)
		}
		rep.HelperIsCreator = isCreatorHelper(rep.Helper)
	}
	if raw, ok := getKey(settings, keyBaseURL); ok {
		if json.Unmarshal(raw, &rep.BaseURL) != nil {
			rep.BaseURL = string(raw)
		}
	}
	for _, key := range []string{keyAuthToken, keyAPIKey} {
		if _, ok := getKey(settings, key); ok {
			rep.Overriding = append(rep.Overriding, key)
		}
	}
	return rep, nil
}

// Gateway is the AI gateway address checked against the server, or the local override
// ("creator config gateway"), which override reports.
func Gateway(ctx context.Context) (url string, override bool, err error) {
	m, err := thisMachine()
	if err != nil {
		return "", false, err
	}
	target, err := findGateway(ctx, &m)
	return target.url, target.override, err
}

// Remove is uninstall's clean-up (framework.Remover). After Undo has put back what setup
// recorded there is usually nothing left. Two cases remain, both recognised by an
// apiKeyHelper that runs a creator's "token" command:
//
//   - Undo succeeded but left the helper because it changed after setup (creator moved):
//     only the helper goes. Everything Undo just restored stays, such as the builder's own
//     env.ANTHROPIC_BASE_URL.
//   - The record was lost or damaged, so Undo couldn't run: the helper and
//     env.ANTHROPIC_BASE_URL go (set together; what was there before can't be known).
//
// An "env" or a settings file left empty goes too. Everything else stays. A settings file
// that isn't valid JSON is left alone and reported.
func (s *claudeSettings) Remove(_ context.Context, opts framework.RemoveOptions) ([]string, error) {
	m, err := s.machine()
	if err != nil {
		return nil, err
	}
	path := s.file(m)
	settings, existed, err := readSettings(path)
	if err != nil {
		return nil, fmt.Errorf("couldn't check %s for PathCreators settings: %w", path, err)
	}
	if !existed || !hasCreatorHelper(settings) {
		return nil, nil
	}
	lines := []string{fmt.Sprintf("apiKeyHelper (it runs creator) from %s", path)}
	removeKey(settings, keyHelper)
	if _, ok := getKey(settings, keyBaseURL); ok && !opts.Undone {
		removeKey(settings, keyBaseURL)
		lines = append(lines, fmt.Sprintf("env.ANTHROPIC_BASE_URL (the PathCreators gateway) from %s", path))
	}
	if env, ok := settings.get("env"); ok {
		if o, err := parseObject(env); err == nil && o.len() == 0 {
			settings.remove("env")
		}
	}
	if opts.DryRun {
		return lines, nil
	}
	if settings.len() == 0 {
		if err := os.Remove(path); err != nil && !errors.Is(err, fs.ErrNotExist) {
			return lines, err
		}
		return lines, nil
	}
	return lines, writeSettings(path, settings)
}
