package steps

// designMCP registers PathCreators' MCP server (design inspiration from Mobbin, E10.S1, INS-05,
// DES-02, and the team's environment: profile, app address, deploy status and logs, E10.S2)
// in Claude Code, with Claude Code's own command:
//
//	claude mcp add-json --scope user pathcreators \
//	  '{"type":"http","url":"<gateway>/design/mcp","headersHelper":"<this creator> mcp-headers"}'
//
// "claude mcp add --transport http" can only store fixed headers, which would put the builder
// token in Claude Code's config file in plain text; add-json registers the same HTTP server
// with a headersHelper instead, which Claude Code runs on connect: "creator mcp-headers" reads
// the token from the keychain and prints the Authorization header. The address is the AI
// gateway's, checked against the server (gateway.go), plus /design/mcp: the token only ever
// goes where the server says. No Mobbin credential reaches this computer (DES-01).
//
// User scope ($CLAUDE_CONFIG_DIR/.claude.json, or ~/.claude.json): plain "claude" gets it in
// every folder. Every change is recorded (setup-state.json, entry "design-mcp"); undo removes
// the server and puts back one the builder had under that name, unless the builder changed it
// since. Uninstall without a record removes an entry only if it runs a creator's
// "mcp-headers".
//
// The server used to be registered as "pathcreators-design". Setup removes such an entry when
// a creator made it (its headersHelper runs "creator mcp-headers"), so Claude Code doesn't
// connect twice; one the builder made themselves is left alone.

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"strings"

	"github.com/estephanbe/pathcreators/cli/internal/setup/framework"
)

const (
	designStepID = "design-mcp"
	// DesignServerName is the MCP server's name in Claude Code: its tools show as
	// mcp__pathcreators__search_screens, mcp__pathcreators__deploy_status and so on.
	DesignServerName = "pathcreators"
	// LegacyDesignServerName is the name it was registered under before (E10.S1). Setup and
	// uninstall remove a creator-made entry of that name.
	LegacyDesignServerName = "pathcreators-design"
	// DesignPath is where the gateway serves the design MCP endpoint.
	DesignPath = "/design/mcp"
)

type designMCP struct {
	m *machine
	// gateway finds the gateway address (tests replace it).
	gateway func(ctx context.Context, m *machine) (gatewayTarget, error)
}

func init() { framework.Register(&designMCP{}) }

type designRecord struct {
	File        string          `json:"file"`
	HadPrevious bool            `json:"had_previous"`
	Previous    json.RawMessage `json:"previous,omitempty"`
	Wrote       json.RawMessage `json:"wrote"`
	// RemovedLegacy: setup removed a creator-made "pathcreators-design" entry (the old name).
	// Undo doesn't bring it back: it was PathCreators' own, now registered under the new name.
	RemovedLegacy bool `json:"removed_legacy,omitempty"`
}

// designServer is the entry Claude Code keeps under mcpServers.
type designServer struct {
	Type          string            `json:"type"`
	URL           string            `json:"url"`
	HeadersHelper string            `json:"headersHelper,omitempty"`
	Headers       map[string]string `json:"headers,omitempty"`
}

func (s *designMCP) ID() string { return designStepID }
func (s *designMCP) Order() int { return 35 }
func (s *designMCP) Title() string {
	return "Connect Claude Code to PathCreators (design inspiration, and your app's deploys and logs)"
}

func (s *designMCP) machine() (*machine, error) {
	if s.m != nil {
		return s.m, nil
	}
	m, err := thisMachine()
	if err != nil {
		return nil, err
	}
	return &m, nil
}

// claudeJSON is Claude Code's user config file, where user-scope MCP servers live.
func claudeJSON(m *machine) string {
	if m.getenv("CLAUDE_CONFIG_DIR") != "" {
		return filepath.Join(m.claudeDir, ".claude.json")
	}
	return filepath.Join(m.home, ".claude.json")
}

// registeredDesign is the server's entry in Claude Code's config now (nil if none).
func registeredDesign(m *machine) (json.RawMessage, error) {
	return registeredServer(m, DesignServerName)
}

// legacyDesign is a creator-made entry under the old name (nil if none, or if the builder made
// it themselves).
func legacyDesign(m *machine) (json.RawMessage, error) {
	raw, err := registeredServer(m, LegacyDesignServerName)
	if err != nil || !isCreatorDesignServer(raw) {
		return nil, err
	}
	return raw, nil
}

// registeredServer is one user-scope MCP server's entry in Claude Code's config (nil if none).
func registeredServer(m *machine, name string) (json.RawMessage, error) {
	path := claudeJSON(m)
	data, err := os.ReadFile(path)
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var config struct {
		MCPServers map[string]json.RawMessage `json:"mcpServers"`
	}
	if err := json.Unmarshal(data, &config); err != nil {
		return nil, fmt.Errorf("%s isn't valid JSON (%v); start Claude Code once to repair it, then run creator setup again", path, err)
	}
	return config.MCPServers[name], nil
}

func (s *designMCP) want(ctx context.Context, m *machine) (designServer, gatewayTarget, string, error) {
	exe, warning, err := creatorPath(m)
	if err != nil {
		return designServer{}, gatewayTarget{}, "", err
	}
	find := s.gateway
	if find == nil {
		find = findGateway
	}
	target, err := find(ctx, m)
	if err != nil {
		return designServer{}, gatewayTarget{}, "", err
	}
	return designServer{
		Type:          "http",
		URL:           strings.TrimRight(target.url, "/") + DesignPath,
		HeadersHelper: quoteArg(exe, m.goos) + " mcp-headers",
	}, target, warning, nil
}

// matches reports whether an entry is exactly what setup wants (no fixed headers either:
// a stored Authorization header would be the token in plain text).
func matches(raw json.RawMessage, want designServer) bool {
	if raw == nil {
		return false
	}
	var got designServer
	if json.Unmarshal(raw, &got) != nil {
		return false
	}
	return got.Type == want.Type && got.URL == want.URL && got.HeadersHelper == want.HeadersHelper && len(got.Headers) == 0
}

// isCreatorDesignServer reports whether an entry is one a creator registered (its
// headersHelper runs a creator's "mcp-headers").
func isCreatorDesignServer(raw json.RawMessage) bool {
	var got designServer
	if raw == nil || json.Unmarshal(raw, &got) != nil {
		return false
	}
	program, rest, ok := splitCommand(strings.TrimSpace(got.HeadersHelper))
	if !ok || strings.TrimSpace(rest) != "mcp-headers" {
		return false
	}
	if i := strings.LastIndexAny(program, `/\`); i >= 0 {
		program = program[i+1:]
	}
	return strings.TrimSuffix(strings.ToLower(program), ".exe") == "creator"
}

func (s *designMCP) Preview(ctx context.Context) ([]string, error) {
	m, err := s.machine()
	if err != nil {
		return nil, err
	}
	want, target, warning, err := s.want(ctx, m)
	if err != nil {
		return nil, err
	}
	lines := []string{
		fmt.Sprintf("run: claude mcp add-json --scope user %s (an http server at %s)", DesignServerName, want.URL),
		fmt.Sprintf("Claude Code gets your sign-in from %q when it connects: your token is not written into its config", want.HeadersHelper),
	}
	if current, err := registeredDesign(m); err == nil && current != nil && !isCreatorDesignServer(current) {
		lines = append(lines, fmt.Sprintf("replace your own %q MCP server in Claude Code (undo puts it back)", DesignServerName))
	}
	if legacy, err := legacyDesign(m); err == nil && legacy != nil {
		lines = append(lines, fmt.Sprintf("remove the old %q MCP server from Claude Code (it is now called %q)", LegacyDesignServerName, DesignServerName))
	}
	if target.override {
		lines = append(lines, "warning: that gateway address is your local override (creator config gateway), not checked against the server")
	}
	if warning != "" {
		lines = append(lines, "warning: "+warning)
	}
	return lines, nil
}

func (s *designMCP) Check(ctx context.Context) (bool, error) {
	m, err := s.machine()
	if err != nil {
		return false, err
	}
	want, _, _, err := s.want(ctx, m)
	if err != nil {
		return false, err
	}
	current, err := registeredDesign(m)
	if err != nil {
		return false, err
	}
	legacy, err := legacyDesign(m)
	if err != nil {
		return false, err
	}
	return matches(current, want) && legacy == nil, nil
}

func (s *designMCP) claude(ctx context.Context, m *machine, args ...string) error {
	claude := findClaude(m)
	if claude == "" {
		return errors.New("this step needs Claude Code, which isn't installed yet; run creator setup again once it is (the step before installs it)")
	}
	out, err := m.run(ctx, claude, args...)
	if err != nil {
		return fmt.Errorf("claude %s didn't work: %v: %s", args[1], err, tail(out, 300))
	}
	return nil
}

func (s *designMCP) Apply(ctx context.Context) error {
	m, err := s.machine()
	if err != nil {
		return err
	}
	want, _, warning, err := s.want(ctx, m)
	if err != nil {
		return err
	}
	current, err := registeredDesign(m)
	if err != nil {
		return err
	}
	var rec designRecord
	found, err := loadRecord(m.creatorDir, designStepID, &rec)
	if err != nil {
		return err
	}
	wrote, err := json.Marshal(want)
	if err != nil {
		return err
	}
	if !found || rec.File != claudeJSON(m) {
		rec = designRecord{File: claudeJSON(m)}
		if current != nil && !isCreatorDesignServer(current) {
			// The builder's own server of that name: undo gives it back.
			rec.HadPrevious, rec.Previous = true, current
		}
	} else if current != nil && !jsonEqual(current, rec.Wrote) && !isCreatorDesignServer(current) {
		// The builder took the name over since setup last ran: that is what undo returns.
		rec.HadPrevious, rec.Previous = true, current
	}
	rec.Wrote = wrote
	legacy, err := legacyDesign(m)
	if err != nil {
		return err
	}
	if legacy != nil {
		rec.RemovedLegacy = true
	}
	// Record first: if Claude Code's command fails half way, undo still knows what to do.
	if err := saveRecord(m.creatorDir, designStepID, rec); err != nil {
		return err
	}
	if current != nil {
		if err := s.claude(ctx, m, "mcp", "remove", "--scope", "user", DesignServerName); err != nil {
			return err
		}
	}
	if warning != "" {
		note("warning: %s", warning)
	}
	if err := s.claude(ctx, m, "mcp", "add-json", "--scope", "user", DesignServerName, string(wrote)); err != nil {
		return err
	}
	if legacy != nil {
		return s.claude(ctx, m, "mcp", "remove", "--scope", "user", LegacyDesignServerName)
	}
	return nil
}

func (s *designMCP) HasRecord(context.Context) (bool, error) {
	m, err := s.machine()
	if err != nil {
		return false, err
	}
	var rec designRecord
	return loadRecord(m.creatorDir, designStepID, &rec)
}

// Undo removes the server setup added and restores the builder's own, from the record alone
// (no server call). An entry the builder changed since is left as it is.
func (s *designMCP) Undo(ctx context.Context) error {
	m, err := s.machine()
	if err != nil {
		return err
	}
	var rec designRecord
	found, err := loadRecord(m.creatorDir, designStepID, &rec)
	if err != nil || !found {
		return err
	}
	current, err := registeredDesign(m)
	if err != nil {
		return err
	}
	switch {
	case current == nil:
		// Already gone.
	case !jsonEqual(current, rec.Wrote) && !isCreatorDesignServer(current):
		note("Left the %q MCP server in Claude Code as it is: it changed after setup.", DesignServerName)
		return saveRecord(m.creatorDir, designStepID, nil)
	default:
		if err := s.claude(ctx, m, "mcp", "remove", "--scope", "user", DesignServerName); err != nil {
			return err
		}
	}
	if rec.HadPrevious {
		if err := s.claude(ctx, m, "mcp", "add-json", "--scope", "user", DesignServerName, string(rec.Previous)); err != nil {
			return err
		}
	}
	return saveRecord(m.creatorDir, designStepID, nil)
}

// Remove is uninstall's clean-up: a design server that runs a creator's "mcp-headers" is
// PathCreators', with or without a record.
func (s *designMCP) Remove(ctx context.Context, opts framework.RemoveOptions) ([]string, error) {
	m, err := s.machine()
	if err != nil {
		return nil, err
	}
	var removed []string
	for _, name := range []string{DesignServerName, LegacyDesignServerName} {
		current, err := registeredServer(m, name)
		if err != nil {
			return removed, err
		}
		if current == nil || !isCreatorDesignServer(current) {
			continue
		}
		line := fmt.Sprintf("the %q MCP server from Claude Code", name)
		if !opts.DryRun {
			if err := s.claude(ctx, m, "mcp", "remove", "--scope", "user", name); err != nil {
				return removed, err
			}
		}
		removed = append(removed, line)
	}
	return removed, nil
}

// DesignMCPReport is what "creator doctor" reads about the design server (it changes nothing).
type DesignMCPReport struct {
	// File is Claude Code's config file holding user-scope MCP servers.
	File string
	// Registered: Claude Code has a server named pathcreators.
	Registered bool
	// Legacy: Claude Code still has a creator-made "pathcreators-design" entry (the old name).
	Legacy bool
	// ReadErr is set when the file can't be read.
	ReadErr error
	// URL and Helper are what is registered now.
	URL    string
	Helper string
	// StoredHeaders: the entry keeps fixed headers (a token in plain text, maybe).
	StoredHeaders bool
	// ByCreator: its headersHelper runs a creator's "mcp-headers".
	ByCreator bool
	// WantURL is what setup registers ("" when the gateway can't be found: see GatewayErr).
	WantURL    string
	GatewayErr error
}

// InspectDesignMCP reads Claude Code's design server entry and what setup would register.
func InspectDesignMCP(ctx context.Context) (DesignMCPReport, error) {
	s := &designMCP{}
	return s.inspect(ctx)
}

func (s *designMCP) inspect(ctx context.Context) (DesignMCPReport, error) {
	m, err := s.machine()
	if err != nil {
		return DesignMCPReport{}, err
	}
	rep := DesignMCPReport{File: claudeJSON(m)}
	current, err := registeredDesign(m)
	if err != nil {
		rep.ReadErr = err
	} else if current != nil {
		var got designServer
		_ = json.Unmarshal(current, &got)
		rep.Registered, rep.URL, rep.Helper = true, got.URL, got.HeadersHelper
		rep.StoredHeaders = len(got.Headers) > 0
		rep.ByCreator = isCreatorDesignServer(current)
	}
	if legacy, err := legacyDesign(m); err == nil && legacy != nil {
		rep.Legacy = true
	}
	if want, _, _, err := s.want(ctx, m); err == nil {
		rep.WantURL = want.URL
	} else {
		rep.GatewayErr = err
	}
	return rep, nil
}

// DesignURL is the one address "creator mcp-headers" may hand the builder token to: the design
// server setup registered (its record: checked against the server when setup ran), or, with
// no record, the design gateway of the gateway the server names now (or the local override).
func DesignURL(ctx context.Context) (string, error) {
	m, err := thisMachine()
	if err != nil {
		return "", err
	}
	var rec designRecord
	if found, err := loadRecord(m.creatorDir, designStepID, &rec); err == nil && found {
		var wrote designServer
		if json.Unmarshal(rec.Wrote, &wrote) == nil && wrote.URL != "" {
			return wrote.URL, nil
		}
	}
	target, err := findGateway(ctx, &m)
	if err != nil {
		return "", err
	}
	return strings.TrimRight(target.url, "/") + DesignPath, nil
}

// SameDesignURL compares two MCP server addresses as Claude Code would reach them.
func SameDesignURL(a, b string) bool {
	return strings.TrimRight(strings.TrimSpace(a), "/") == strings.TrimRight(strings.TrimSpace(b), "/")
}
