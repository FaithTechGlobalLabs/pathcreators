package steps

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/faithtech/pathcreators/cli/internal/config"
	"github.com/faithtech/pathcreators/cli/internal/keychain"
	"github.com/faithtech/pathcreators/cli/internal/launch"
	"github.com/faithtech/pathcreators/cli/internal/release"
	"github.com/faithtech/pathcreators/cli/internal/setup/framework"
	"github.com/faithtech/pathcreators/cli/internal/signin"
	"github.com/faithtech/pathcreators/cli/internal/version"
)

// faithtechPlugin installs the FaithTech Claude Code plugin (E06.S6; CRT-05, CRT-06, CRT-08,
// INS-03): the version pinned for the builder's event, downloaded from the signed plugin
// channel and checked before it is unpacked into Creator's own folder (a local plugin
// marketplace, see package launch). Then, so that plain "claude" gets it too, it adds two
// keys to Claude Code's user settings (supported settings, ADR-009):
//
//	"extraKnownMarketplaces": {"pathcreators": {"source": {"source": "directory", "path": …}}}
//	"enabledPlugins": {"faithtech@pathcreators": true}
//
// Claude Code loads a plugin from a local-path marketplace in place, so when the pre-flight
// or a re-run of setup swaps in the event's new pinned version, plain claude follows.
//
// Like claude-settings, every change is recorded (setup-state.json, entry "faithtech-plugin")
// and undo works from the record alone, offline: it restores what each key held before,
// unless the builder changed it since, and removes the plugin folder. A server that doesn't
// offer the plugin yet leaves nothing to do.
type faithtechPlugin struct {
	m *machine
	// pinned finds the version to install (tests replace it); nil ref: none offered.
	pinned func(ctx context.Context, m *machine) (*launch.PluginRef, error)
	// install puts ref into Creator's folder (tests replace it).
	install func(ctx context.Context, m *machine, ref launch.PluginRef) error

	// The answer is kept for a minute: one setup run checks, previews, applies and checks
	// again, and the server needs asking only once (CRT-03).
	found    *launch.PluginRef
	foundAt  time.Time
	foundFor string
}

const pluginStepID = "faithtech-plugin"

const (
	keyMarketplace = "extraKnownMarketplaces." + launch.MarketplaceName
	keyEnabled     = "enabledPlugins." + launch.PluginID
)

type pluginRecord struct {
	File          string            `json:"file"`
	CreatedFile   bool              `json:"created_file"`
	CreatedParent map[string]bool   `json:"created_parent"`
	Changes       map[string]change `json:"changes"`
	Installed     string            `json:"installed_dir"`
}

func init() { framework.Register(&faithtechPlugin{}) }

func (s *faithtechPlugin) ID() string { return pluginStepID }
func (s *faithtechPlugin) Order() int { return 50 }
func (s *faithtechPlugin) Title() string {
	return "Install the FaithTech plugin for Claude Code (the FaithTech voice, a welcome, /team-status and /help-me), also for plain \"claude\""
}

func (s *faithtechPlugin) machine() (*machine, error) {
	if s.m != nil {
		return s.m, nil
	}
	m, err := thisMachine()
	if err != nil {
		return nil, err
	}
	return &m, nil
}

func (s *faithtechPlugin) want(m *machine) map[string]json.RawMessage {
	return map[string]json.RawMessage{
		keyMarketplace: encode(map[string]any{"source": map[string]string{"source": "directory", "path": launch.MarketplaceDir(m.creatorDir)}}),
		keyEnabled:     json.RawMessage("true"),
	}
}

func (s *faithtechPlugin) ref(ctx context.Context, m *machine) (*launch.PluginRef, error) {
	if s.foundFor == m.creatorDir && time.Since(s.foundAt) < time.Minute {
		return s.found, nil
	}
	find := s.pinned
	if find == nil {
		find = pinnedPlugin
	}
	ref, err := find(ctx, m)
	if err == nil {
		s.found, s.foundAt, s.foundFor = ref, time.Now(), m.creatorDir
	}
	return ref, err
}

func (s *faithtechPlugin) Check(ctx context.Context) (bool, error) {
	m, err := s.machine()
	if err != nil {
		return false, err
	}
	ref, err := s.ref(ctx, m)
	if err != nil {
		return false, err
	}
	if ref == nil {
		return true, nil // nothing offered: nothing to do
	}
	if have, err := launch.InstalledPluginVersion(launch.PluginDir(m.creatorDir)); err != nil || launch.WantsPlugin(have, *ref) {
		return false, nil
	}
	settings, _, err := readSettings(s.file(m))
	if err != nil {
		return false, err
	}
	for key, value := range s.want(m) {
		if current, ok := getKey(settings, key); !ok || !jsonEqual(current, value) {
			return false, nil
		}
	}
	return true, nil
}

func (s *faithtechPlugin) file(m *machine) string { return filepath.Join(m.claudeDir, "settings.json") }

func (s *faithtechPlugin) Preview(ctx context.Context) ([]string, error) {
	m, err := s.machine()
	if err != nil {
		return nil, err
	}
	ref, err := s.ref(ctx, m)
	if err != nil || ref == nil {
		return nil, err
	}
	return []string{
		fmt.Sprintf("download the FaithTech plugin v%s (your event's version), check its signature, and keep it in %s", ref.Version, launch.PluginDir(m.creatorDir)),
		fmt.Sprintf("in %s: add the \"%s\" plugin marketplace (that folder) and turn on %s, so plain \"claude\" gets it too", s.file(m), launch.MarketplaceName, launch.PluginID),
	}, nil
}

func (s *faithtechPlugin) Apply(ctx context.Context) error {
	m, err := s.machine()
	if err != nil {
		return err
	}
	ref, err := s.ref(ctx, m)
	if err != nil || ref == nil {
		return err
	}
	var rec pluginRecord
	found, err := loadRecord(m.creatorDir, pluginStepID, &rec)
	if err != nil {
		return err
	}
	path := s.file(m)
	settings, existed, err := readSettings(path)
	if err != nil {
		return err
	}
	if !found || rec.File != path {
		rec = pluginRecord{File: path, CreatedFile: !existed, CreatedParent: map[string]bool{}, Changes: map[string]change{}}
		for _, key := range []string{keyMarketplace, keyEnabled} {
			parent, _ := splitKey(key)
			_, had := settings.get(parent)
			rec.CreatedParent[parent] = !had
		}
	}
	if have, err := launch.InstalledPluginVersion(launch.PluginDir(m.creatorDir)); err != nil || launch.WantsPlugin(have, *ref) {
		rec.Installed = launch.MarketplaceDir(m.creatorDir)
		// Record first: if the download fails half way, undo still knows the folder is ours.
		if err := saveRecord(m.creatorDir, pluginStepID, rec); err != nil {
			return err
		}
		inst := s.install
		if inst == nil {
			inst = installPlugin
		}
		if err := inst(ctx, m, *ref); err != nil {
			return err
		}
		note("FaithTech plugin v%s installed.", ref.Version)
	}
	for key, value := range s.want(m) {
		current, present := getKey(settings, key)
		c, known := rec.Changes[key]
		if !(known && c.stillHolds(current, present)) {
			c = change{HadPrevious: present, Previous: current}
		}
		if err := setKey(settings, key, value); err != nil {
			return fmt.Errorf("%s: %w", path, err)
		}
		c.Removed, c.Wrote = false, value
		rec.Changes[key] = c
	}
	if err := saveRecord(m.creatorDir, pluginStepID, rec); err != nil {
		return err
	}
	return writeSettings(path, settings)
}

func (s *faithtechPlugin) HasRecord(context.Context) (bool, error) {
	m, err := s.machine()
	if err != nil {
		return false, err
	}
	var rec pluginRecord
	return loadRecord(m.creatorDir, pluginStepID, &rec)
}

// Undo puts back what each key held before setup (unless the builder changed it since) and
// removes the plugin folder setup made, from the record alone.
func (s *faithtechPlugin) Undo(context.Context) error {
	m, err := s.machine()
	if err != nil {
		return err
	}
	var rec pluginRecord
	found, err := loadRecord(m.creatorDir, pluginStepID, &rec)
	if err != nil || !found {
		return err
	}
	if rec.File != "" {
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
			dropEmptyParents(settings, rec.CreatedParent)
			if rec.CreatedFile && settings.len() == 0 {
				if err := os.Remove(rec.File); err != nil && !errors.Is(err, os.ErrNotExist) {
					return err
				}
			} else if err := writeSettings(rec.File, settings); err != nil {
				return err
			}
		}
	}
	if rec.Installed != "" {
		if err := os.RemoveAll(rec.Installed); err != nil {
			return err
		}
	}
	return saveRecord(m.creatorDir, pluginStepID, nil)
}

func dropEmptyParents(settings *object, created map[string]bool) {
	for parent, made := range created {
		if !made {
			continue
		}
		if raw, ok := settings.get(parent); ok {
			if o, err := parseObject(raw); err == nil && o.len() == 0 {
				settings.remove(parent)
			}
		}
	}
}

// Remove is uninstall's clean-up when the record is missing or damaged (framework.Remover):
// the two keys go if they are recognisably Creator's (the marketplace named "pathcreators"
// pointing at Creator's folder, or at a "plugins" folder in any PathCreators folder, and
// faithtech@pathcreators),
// and so does an object they leave empty. The plugin folder goes with Creator's folder.
func (s *faithtechPlugin) Remove(_ context.Context, opts framework.RemoveOptions) ([]string, error) {
	m, err := s.machine()
	if err != nil {
		return nil, err
	}
	path := s.file(m)
	settings, existed, err := readSettings(path)
	if err != nil {
		return nil, fmt.Errorf("couldn't check %s for the FaithTech plugin: %w", path, err)
	}
	if !existed {
		return nil, nil
	}
	var lines []string
	if raw, ok := getKey(settings, keyMarketplace); ok && isOurMarketplace(raw, launch.MarketplaceDir(m.creatorDir)) {
		removeKey(settings, keyMarketplace)
		lines = append(lines, fmt.Sprintf("the %q plugin marketplace from %s", launch.MarketplaceName, path))
	}
	if _, ok := getKey(settings, keyEnabled); ok && len(lines) > 0 {
		removeKey(settings, keyEnabled)
		lines = append(lines, fmt.Sprintf("%s from %s", launch.PluginID, path))
	}
	if len(lines) == 0 {
		return nil, nil
	}
	dropEmptyParents(settings, map[string]bool{"extraKnownMarketplaces": true, "enabledPlugins": true})
	if opts.DryRun {
		return lines, nil
	}
	if settings.len() == 0 {
		return lines, os.Remove(path)
	}
	return lines, writeSettings(path, settings)
}

func isOurMarketplace(raw json.RawMessage, ours string) bool {
	var v struct {
		Source struct {
			Source string `json:"source"`
			Path   string `json:"path"`
		} `json:"source"`
	}
	if json.Unmarshal(raw, &v) != nil || v.Source.Source != "directory" {
		return false
	}
	if filepath.Clean(v.Source.Path) == filepath.Clean(ours) {
		return true
	}
	dir, base := filepath.Split(filepath.Clean(v.Source.Path))
	return base == "plugins" && strings.EqualFold(filepath.Base(filepath.Clean(dir)), "pathcreators")
}

// --- finding and fetching the pinned version -----------------------------------------------

// pinnedPlugin asks the server which version the builder's event uses (the session status,
// with the builder token), or, before sign-in, the version for new installs (public).
func pinnedPlugin(ctx context.Context, m *machine) (*launch.PluginRef, error) {
	server, err := config.Server("", m.creatorDir)
	if err != nil {
		return nil, err
	}
	ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	client := &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	agent := "creator/" + version.Get().Version + " (setup)"
	if cred, _, err := (signin.Vault{Store: keychain.New(m.creatorDir, m.goos)}).Load(server); err == nil && !cred.Expired(time.Now()) {
		st, err := launch.Fetch(ctx, client, server, cred.Token, agent)
		if err == nil {
			return st.Plugin, nil
		}
		var fe *launch.FetchError
		if errors.As(err, &fe) && fe.Kind == launch.ErrKindUnreachable {
			return nil, fmt.Errorf("couldn't reach PathCreators at %s to find your event's FaithTech plugin", server)
		}
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, server+"/api/creator/plugin", nil)
	if err != nil {
		return nil, err
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("couldn't reach PathCreators at %s to find the FaithTech plugin", server)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, nil // not offered by this server (yet)
	}
	var body struct {
		Available bool   `json:"available"`
		Version   string `json:"version"`
		File      string `json:"file"`
		SHA256    string `json:"sha256"`
	}
	if json.NewDecoder(io.LimitReader(resp.Body, 64<<10)).Decode(&body) != nil || !body.Available {
		return nil, nil
	}
	return &launch.PluginRef{Version: body.Version, File: body.File, SHA256: body.SHA256}, nil // never event-pinned
}

func installPlugin(ctx context.Context, m *machine, ref launch.PluginRef) error {
	server, err := config.Server("", m.creatorDir)
	if err != nil {
		return err
	}
	return launch.InstallPlugin(ctx, release.NewFetcher(server, "creator/"+version.Get().Version+" (setup)"), ref, m.creatorDir)
}

// PluginSettingsReport says whether plain "claude" loads the FaithTech plugin from Creator's
// folder: what "creator doctor" checks for CRT-08. It only reads.
type PluginSettingsReport struct {
	File          string
	ReadErr       error
	Marketplace   bool   // extraKnownMarketplaces.pathcreators points at Creator's folder
	Enabled       bool   // enabledPlugins["faithtech@pathcreators"] is true
	PluginDir     string // Creator's copy of the plugin
	PluginVersion string // its version ("" if missing)
}

// InspectPluginSettings reads Claude Code's user settings and Creator's plugin folder.
func InspectPluginSettings() (PluginSettingsReport, error) {
	s := &faithtechPlugin{}
	m, err := s.machine()
	if err != nil {
		return PluginSettingsReport{}, err
	}
	rep := PluginSettingsReport{File: s.file(m), PluginDir: launch.PluginDir(m.creatorDir)}
	rep.PluginVersion, _ = launch.InstalledPluginVersion(rep.PluginDir)
	settings, _, err := readSettings(rep.File)
	if err != nil {
		rep.ReadErr = err
		return rep, nil
	}
	want := s.want(m)
	if raw, ok := getKey(settings, keyMarketplace); ok && jsonEqual(raw, want[keyMarketplace]) {
		rep.Marketplace = true
	}
	if raw, ok := getKey(settings, keyEnabled); ok && jsonEqual(raw, want[keyEnabled]) {
		rep.Enabled = true
	}
	return rep, nil
}

// PinnedPlugin is the FaithTech plugin the server names for the builder's event (nil when the
// server doesn't offer one).
func PinnedPlugin(ctx context.Context) (*launch.PluginRef, error) {
	m, err := thisMachine()
	if err != nil {
		return nil, err
	}
	return pinnedPlugin(ctx, &m)
}
