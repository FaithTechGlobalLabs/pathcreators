package steps

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strings"

	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
)

// claudeSettings points Claude Code at the PathCreators AI gateway (INS-03, GW-04) in its
// user settings file ($CLAUDE_CONFIG_DIR/settings.json, usually ~/.claude/settings.json), so
// plain "claude" works too (CRT-08):
//
//	"apiKeyHelper": "<this creator> token"          the builder token, never an upstream key
//	"env": {"ANTHROPIC_BASE_URL": "<the gateway>"}  checked against the server (gateway.go)
//
// ANTHROPIC_API_KEY and ANTHROPIC_AUTH_TOKEN take priority over apiKeyHelper, so if the
// settings' "env" holds one, setup removes it (shown in the preview the builder agrees to;
// undo puts it back). One set in the shell can't be changed from here: setup says so.
//
// Everything else stays as it is, in its order. Claude Code's own sign-in options
// (forceLoginMethod, allowedProviders...) are never touched: a builder can still /login with
// their own account (ADR-009). Every change is recorded (setup-state.json), and undo works
// from that record alone, offline: it restores each value setup replaced, unless the builder
// changed it since, which it leaves and reports.
type claudeSettings struct {
	m *machine
	// gateway finds the gateway address (tests replace it).
	gateway func(ctx context.Context, m *machine) (gatewayTarget, error)
}

const settingsStepID = "claude-settings"

func init() { framework.Register(&claudeSettings{}) }

const (
	keyHelper    = "apiKeyHelper"
	keyBaseURL   = "env.ANTHROPIC_BASE_URL"
	keyAPIKey    = "env.ANTHROPIC_API_KEY"
	keyAuthToken = "env.ANTHROPIC_AUTH_TOKEN"
)

// overriding are the variables that win over apiKeyHelper in Claude Code.
var overriding = []string{"ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_API_KEY"}

// change is one managed key: what was there before, and what setup left.
type change struct {
	HadPrevious bool            `json:"had_previous"`
	Previous    json.RawMessage `json:"previous,omitempty"`
	Removed     bool            `json:"removed"` // setup removed the key (else it wrote Wrote)
	Wrote       json.RawMessage `json:"wrote,omitempty"`
}

type settingsRecord struct {
	File        string            `json:"file"`
	CreatedFile bool              `json:"created_file"`
	CreatedEnv  bool              `json:"created_env"`
	Changes     map[string]change `json:"changes"`
}

func (s *claudeSettings) ID() string { return settingsStepID }
func (s *claudeSettings) Order() int { return 20 }

func (s *claudeSettings) Title() string {
	path := "~/.claude/settings.json"
	if m, err := s.machine(); err == nil {
		path = s.file(m)
	}
	return fmt.Sprintf("Point Claude Code at the PathCreators AI gateway (in %s; your other settings and sign-in options stay as they are)", path)
}

func (s *claudeSettings) machine() (*machine, error) {
	if s.m != nil {
		return s.m, nil
	}
	// Not cached: the registered step lives for the whole process, and the folders it
	// works on come from the environment (tests change it between runs).
	m, err := thisMachine()
	if err != nil {
		return nil, err
	}
	return &m, nil
}

func (s *claudeSettings) file(m *machine) string { return filepath.Join(m.claudeDir, "settings.json") }

// plan is what setup wants: values to set (nil = remove), plus notes for the builder.
type plan struct {
	set   map[string]json.RawMessage
	notes []string
}

func (s *claudeSettings) plan(ctx context.Context, m *machine, settings *object) (plan, error) {
	exe, warning, err := creatorPath(m)
	if err != nil {
		return plan{}, err
	}
	find := s.gateway
	if find == nil {
		find = findGateway
	}
	target, err := find(ctx, m)
	if err != nil {
		return plan{}, err
	}
	helper := quoteArg(exe, m.goos) + " token"
	p := plan{set: map[string]json.RawMessage{
		keyHelper:  encode(helper),
		keyBaseURL: encode(target.url),
	}}
	p.notes = append(p.notes,
		fmt.Sprintf("set apiKeyHelper to: %s", helper),
		fmt.Sprintf("set env.ANTHROPIC_BASE_URL to: %s", target.url))
	if target.override {
		p.notes = append(p.notes, "warning: that gateway address is your local override (creator config gateway), not checked against the server")
	}
	if warning != "" {
		p.notes = append(p.notes, "warning: "+warning)
	}
	for _, key := range []string{keyAuthToken, keyAPIKey} {
		if _, ok := getKey(settings, key); ok {
			p.set[key] = nil
			p.notes = append(p.notes, fmt.Sprintf("remove %s from the settings: it would take priority over your builder token (undo puts it back)", key))
		}
	}
	for _, name := range overriding {
		if m.getenv(name) != "" {
			p.notes = append(p.notes, fmt.Sprintf("warning: %s is set in your shell, and Claude Code uses it instead of PathCreators. Setup can't change your shell: remove it from your shell profile (for example ~/.zshrc or ~/.bashrc), then open a new terminal", name))
		}
	}
	return p, nil
}

// creatorPath is this creator's stable path for apiKeyHelper (symlinks resolved). A "go run"
// build is refused (it vanishes after the run); a copy in a temporary folder is a warning.
func creatorPath(m *machine) (string, string, error) {
	exe, err := m.executable()
	if err != nil {
		return "", "", fmt.Errorf("can't find where creator is installed: %w", err)
	}
	if resolved, err := filepath.EvalSymlinks(exe); err == nil {
		exe = resolved
	}
	if strings.Contains(filepath.ToSlash(exe), "/go-build") {
		return "", "", errors.New("this creator is a temporary build (go run), which disappears when it exits; install creator, then run its setup")
	}
	if m.tempDir != "" && strings.HasPrefix(exe, filepath.Clean(m.tempDir)+string(filepath.Separator)) {
		return exe, fmt.Sprintf("creator is running from a temporary folder (%s); Claude Code will stop working if it is deleted", exe), nil
	}
	return exe, "", nil
}

func (s *claudeSettings) Preview(ctx context.Context) ([]string, error) {
	m, err := s.machine()
	if err != nil {
		return nil, err
	}
	settings, _, err := readSettings(s.file(m))
	if err != nil {
		return nil, err
	}
	p, err := s.plan(ctx, m, settings)
	if err != nil {
		return nil, err
	}
	lines := p.notes
	if target, _ := resolveLink(s.file(m)); target != s.file(m) {
		lines = append(lines, fmt.Sprintf("settings.json is a link: the change goes to %s", target))
	}
	return lines, nil
}

func (s *claudeSettings) Check(ctx context.Context) (bool, error) {
	m, err := s.machine()
	if err != nil {
		return false, err
	}
	settings, _, err := readSettings(s.file(m))
	if err != nil {
		return false, err
	}
	p, err := s.plan(ctx, m, settings)
	if err != nil {
		return false, err
	}
	for key, value := range p.set {
		current, ok := getKey(settings, key)
		if value == nil && ok || value != nil && (!ok || !jsonEqual(current, value)) {
			return false, nil
		}
	}
	return true, nil
}

func (s *claudeSettings) Apply(ctx context.Context) error {
	m, err := s.machine()
	if err != nil {
		return err
	}
	path := s.file(m)
	settings, existed, err := readSettings(path)
	if err != nil {
		return err
	}
	p, err := s.plan(ctx, m, settings)
	if err != nil {
		return err
	}
	var rec settingsRecord
	found, err := loadRecord(m.creatorDir, settingsStepID, &rec)
	if err != nil {
		return err
	}
	ours := hasCreatorHelper(settings)
	if !found || rec.File != path {
		_, hadEnv := settings.get("env")
		rec = settingsRecord{File: path, CreatedFile: !existed, CreatedEnv: !hadEnv, Changes: map[string]change{}}
		if ours {
			// The record was lost but PathCreators' values are there: an "env" or a file
			// holding nothing else is PathCreators' too, for undo to remove.
			rest := settings.clone()
			removeKey(rest, keyHelper)
			removeKey(rest, keyBaseURL)
			if env, ok := rest.get("env"); ok {
				if o, err := parseObject(env); err == nil && o.len() == 0 {
					rec.CreatedEnv = true
					rest.remove("env")
				}
			}
			rec.CreatedFile = rec.CreatedFile || rest.len() == 0
		}
	}
	for key, value := range p.set {
		current, present := getKey(settings, key)
		c, known := rec.Changes[key]
		switch {
		case known && c.stillHolds(current, present):
			// Unchanged since setup wrote it.
		case ours && managed(key):
			// Repair. The settings still run a creator as apiKeyHelper, so the helper and
			// the gateway address are still PathCreators' own, drifted (a moved creator, an
			// edited address): they are not the builder's to give back. Undo keeps
			// returning what was there before PathCreators first set the key (nothing, if
			// the record was lost).
			if !known {
				c = change{}
			}
		default:
			// First change of this key, or the builder took it over since setup last ran:
			// what is there now is what undo must give back.
			c = change{HadPrevious: present, Previous: current}
		}
		if value == nil {
			removeKey(settings, key)
			c.Removed, c.Wrote = true, nil
		} else {
			if err := setKey(settings, key, value); err != nil {
				return fmt.Errorf("%s: %w", path, err)
			}
			c.Removed, c.Wrote = false, value
		}
		rec.Changes[key] = c
	}
	// Record first: if writing the settings fails, undo still knows what to restore.
	if err := saveRecord(m.creatorDir, settingsStepID, rec); err != nil {
		return err
	}
	for _, line := range p.notes {
		if strings.HasPrefix(line, "warning:") {
			note("%s", line)
		}
	}
	return writeSettings(path, settings)
}

// managed are the keys PathCreators owns while Claude Code runs a creator as apiKeyHelper.
// (A key setup removed, such as env.ANTHROPIC_API_KEY, is always the builder's.)
func managed(key string) bool { return key == keyHelper || key == keyBaseURL }

// hasCreatorHelper reports whether the settings' apiKeyHelper runs a creator's "token" command
// (this one or any other copy, wherever it is).
func hasCreatorHelper(settings *object) bool {
	raw, ok := settings.get(keyHelper)
	if !ok {
		return false
	}
	var helper string
	if json.Unmarshal(raw, &helper) != nil {
		return false
	}
	return isCreatorHelper(helper)
}

// isCreatorHelper reports whether an apiKeyHelper command is "<path to creator> token ...",
// with the path plain, single-quoted (sh) or double-quoted (Windows), as quoteArg writes it.
func isCreatorHelper(helper string) bool {
	program, rest, ok := splitCommand(strings.TrimSpace(helper))
	if !ok {
		return false
	}
	args := strings.Fields(rest)
	if len(args) == 0 || args[0] != "token" {
		return false
	}
	if i := strings.LastIndexAny(program, `/\`); i >= 0 {
		program = program[i+1:]
	}
	return strings.TrimSuffix(strings.ToLower(program), ".exe") == "creator"
}

// splitCommand splits "program rest" where program may be quoted as quoteArg quotes it.
func splitCommand(cmd string) (program, rest string, ok bool) {
	switch {
	case strings.HasPrefix(cmd, "'"):
		var b strings.Builder
		for i := 1; i < len(cmd); {
			switch {
			case strings.HasPrefix(cmd[i:], `'\''`):
				b.WriteByte('\'')
				i += 4
			case cmd[i] == '\'':
				return b.String(), cmd[i+1:], i+1 == len(cmd) || cmd[i+1] == ' '
			default:
				b.WriteByte(cmd[i])
				i++
			}
		}
		return "", "", false
	case strings.HasPrefix(cmd, `"`):
		end := strings.Index(cmd[1:], `"`) + 1
		if end == 0 {
			return "", "", false
		}
		return cmd[1:end], cmd[end+1:], end+1 == len(cmd) || cmd[end+1] == ' '
	default:
		program, rest, _ = strings.Cut(cmd, " ")
		return program, rest, program != ""
	}
}

// stillHolds reports whether a key still has the value setup left there.
func (c change) stillHolds(current json.RawMessage, present bool) bool {
	if c.Removed {
		return !present
	}
	return present && jsonEqual(current, c.Wrote)
}

func (s *claudeSettings) HasRecord(context.Context) (bool, error) {
	m, err := s.machine()
	if err != nil {
		return false, err
	}
	var rec settingsRecord
	return loadRecord(m.creatorDir, settingsStepID, &rec)
}

// Undo restores what setup replaced, from the record alone (no server call).
func (s *claudeSettings) Undo(context.Context) error {
	m, err := s.machine()
	if err != nil {
		return err
	}
	var rec settingsRecord
	found, err := loadRecord(m.creatorDir, settingsStepID, &rec)
	if err != nil || !found {
		return err
	}
	settings, existed, err := readSettings(rec.File)
	if err != nil {
		return err
	}
	if existed {
		for _, key := range sortedKeys(rec.Changes) {
			c := rec.Changes[key]
			current, present := getKey(settings, key)
			if !c.stillHolds(current, present) {
				note("Left %s as it is: it changed after setup.", key)
				continue
			}
			if c.HadPrevious {
				if err := setKey(settings, key, c.Previous); err != nil {
					return err
				}
			} else {
				removeKey(settings, key)
			}
		}
		if env, ok := settings.get("env"); ok && rec.CreatedEnv {
			if o, err := parseObject(env); err == nil && o.len() == 0 {
				settings.remove("env")
			}
		}
		if rec.CreatedFile && settings.len() == 0 {
			if err := os.Remove(rec.File); err != nil && !errors.Is(err, fs.ErrNotExist) {
				return err
			}
		} else if err := writeSettings(rec.File, settings); err != nil {
			return err
		}
	}
	return saveRecord(m.creatorDir, settingsStepID, nil)
}

func sortedKeys(m map[string]change) []string {
	keys := make([]string, 0, len(m))
	for k := range m {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	return keys
}

// --- Claude Code's settings file ----------------------------------------------------------

func readSettings(path string) (*object, bool, error) {
	data, err := os.ReadFile(path)
	if errors.Is(err, fs.ErrNotExist) {
		return newObject(), false, nil
	}
	if err != nil {
		return nil, false, err
	}
	settings, err := parseObject(data)
	if err != nil {
		return nil, true, fmt.Errorf("%s isn't valid JSON (%v); fix it, or move it away, then run creator setup again", path, err)
	}
	return settings, true, nil
}

func writeSettings(path string, settings *object) error {
	target, err := resolveLink(path)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(filepath.Dir(target), 0o700); err != nil {
		return err
	}
	data, err := settings.pretty()
	if err != nil {
		return err
	}
	return writeFileAtomic(target, data, 0o600)
}

// Keys are "name" or "env.NAME" (one level of nesting is all setup needs).
func splitKey(key string) (string, string) {
	parent, child, _ := strings.Cut(key, ".")
	return parent, child
}

func getKey(settings *object, key string) (json.RawMessage, bool) {
	parent, child := splitKey(key)
	value, ok := settings.get(parent)
	if !ok || child == "" {
		return value, ok
	}
	nested, err := parseObject(value)
	if err != nil {
		return nil, false
	}
	return nested.get(child)
}

func setKey(settings *object, key string, value json.RawMessage) error {
	parent, child := splitKey(key)
	if child == "" {
		settings.set(parent, value)
		return nil
	}
	nested := newObject()
	if existing, ok := settings.get(parent); ok {
		var err error
		if nested, err = parseObject(existing); err != nil {
			return fmt.Errorf("%q should be an object", parent)
		}
	}
	nested.set(child, value)
	settings.set(parent, nested.compact())
	return nil
}

func removeKey(settings *object, key string) {
	parent, child := splitKey(key)
	if child == "" {
		settings.remove(parent)
		return
	}
	existing, ok := settings.get(parent)
	if !ok {
		return
	}
	nested, err := parseObject(existing)
	if err != nil {
		return
	}
	nested.remove(child)
	settings.set(parent, nested.compact())
}
