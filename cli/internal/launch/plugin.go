package launch

// The FaithTech plugin on this computer (CRT-05, CRT-06, CRT-08).
//
// Creator keeps the plugin version pinned for the event in its own folder, laid out as a
// Claude Code plugin marketplace on a local path:
//
//	<Creator's folder>/plugins/.claude-plugin/marketplace.json   marketplace "pathcreators"
//	<Creator's folder>/plugins/faithtech/                        the plugin, as signed
//
// Creator sessions load it with --plugin-dir. "creator setup" also declares the marketplace
// and enables faithtech@pathcreators in Claude Code's user settings, so plain "claude" loads
// the same folder in place: when Creator swaps in a new version, both follow it. Bundles come
// from the signed plugin channel and are checked (package release) before anything is
// unpacked.

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path"
	"path/filepath"
	"strings"

	"github.com/faithtech/pathcreators/cli/internal/release"
)

// Names Claude Code sees.
const (
	MarketplaceName = "pathcreators"
	PluginName      = "faithtech"
	PluginID        = PluginName + "@" + MarketplaceName
	// PluginChannel is where the server serves the signed plugin bundles.
	PluginChannel = "/api/creator/plugin/download"
)

const (
	maxBundle     = 20 << 20
	maxUnpacked   = 50 << 20
	maxFiles      = 2000
	marketplaceJS = ".claude-plugin/marketplace.json"
)

// MarketplaceDir is the local marketplace inside Creator's folder.
func MarketplaceDir(creatorDir string) string { return filepath.Join(creatorDir, "plugins") }

// PluginDir is the plugin itself.
func PluginDir(creatorDir string) string {
	return filepath.Join(MarketplaceDir(creatorDir), PluginName)
}

// InstalledPluginVersion is the version of the plugin in dir ("" with an error when there is
// none or it can't be read).
func InstalledPluginVersion(dir string) (string, error) {
	data, err := os.ReadFile(filepath.Join(dir, ".claude-plugin", "plugin.json"))
	if err != nil {
		return "", err
	}
	var m struct {
		Name    string `json:"name"`
		Version string `json:"version"`
	}
	if err := json.Unmarshal(data, &m); err != nil {
		return "", fmt.Errorf("the FaithTech plugin's manifest is damaged: %w", err)
	}
	if m.Name != PluginName || m.Version == "" {
		return "", errors.New("the FaithTech plugin's manifest is not the one PathCreators ships")
	}
	return m.Version, nil
}

// WantsPlugin reports whether ref should replace the installed version have. Creator never
// goes back to an older plugin, unless the event explicitly pins that older version.
func WantsPlugin(have string, ref PluginRef) bool {
	switch {
	case ref.Version == "" || have == ref.Version:
		return false
	case have == "":
		return true
	case release.Older(ref.Version, have) && !ref.EventPinned:
		return false
	}
	return true
}

// InstallPlugin downloads the bundle ref names from the signed channel, checks it and swaps it
// in as the plugin in creatorDir (old version out, new one in, in two renames).
func InstallPlugin(ctx context.Context, f *release.Fetcher, ref PluginRef, creatorDir string) error {
	key, err := f.TrustedKey(ctx)
	if err != nil {
		return err
	}
	sums, err := f.SignedSums(ctx, key, PluginChannel)
	if err != nil {
		return fmt.Errorf("couldn't check the FaithTech plugin download: %w", err)
	}
	if want, ok := sums.Files[ref.File]; !ok || (ref.SHA256 != "" && want != ref.SHA256) {
		return fmt.Errorf("the FaithTech plugin %s isn't in the signed plugin channel", ref.Version)
	}
	bundle, err := f.Get(ctx, PluginChannel+"/"+ref.File, maxBundle)
	if err != nil {
		return fmt.Errorf("couldn't download the FaithTech plugin: %w", err)
	}
	if err := sums.Check(ref.File, bundle); err != nil {
		return err
	}
	return installBundle(bundle, ref.Version, creatorDir)
}

func installBundle(bundle []byte, version, creatorDir string) error {
	root := MarketplaceDir(creatorDir)
	if err := os.MkdirAll(root, 0o700); err != nil {
		return err
	}
	staging, err := os.MkdirTemp(root, ".faithtech-new-")
	if err != nil {
		return err
	}
	defer os.RemoveAll(staging)
	if err := unpack(bundle, staging); err != nil {
		return fmt.Errorf("the FaithTech plugin bundle can't be unpacked: %w", err)
	}
	got, err := InstalledPluginVersion(staging)
	if err != nil {
		return err
	}
	if got != version {
		return fmt.Errorf("the FaithTech plugin bundle holds version %s, not %s", got, version)
	}
	target := PluginDir(creatorDir)
	var old string
	if _, err := os.Lstat(target); err == nil {
		old = target + ".old"
		_ = os.RemoveAll(old)
		if err := os.Rename(target, old); err != nil {
			return err
		}
	}
	if err := os.Rename(staging, target); err != nil {
		if old != "" {
			_ = os.Rename(old, target)
		}
		return err
	}
	if old != "" {
		_ = os.RemoveAll(old)
	}
	// After the swap, so the manifest never names a version that isn't there.
	return WriteMarketplace(creatorDir, version)
}

// WriteMarketplace writes the local marketplace manifest Claude Code reads.
func WriteMarketplace(creatorDir, version string) error {
	m := map[string]any{
		"name":  MarketplaceName,
		"owner": map[string]string{"name": "FaithTech PathCreators"},
		"metadata": map[string]string{
			"description": "Managed by Creator: the FaithTech plugin version pinned for your event.",
		},
		"plugins": []map[string]string{{
			"name":        PluginName,
			"source":      "./" + PluginName,
			"version":     version,
			"description": "FaithTech PathCreators: voice, welcome, purpose reminders, /team-status and /help-me.",
		}},
	}
	data, err := json.MarshalIndent(m, "", "  ")
	if err != nil {
		return err
	}
	dir := filepath.Join(MarketplaceDir(creatorDir), ".claude-plugin")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	return writeAtomic(filepath.Join(MarketplaceDir(creatorDir), filepath.FromSlash(marketplaceJS)), append(data, '\n'), 0o600)
}

// unpack extracts a .tar.gz into dir, refusing anything but plain files and folders inside it.
func unpack(bundle []byte, dir string) error {
	gz, err := gzip.NewReader(bytes.NewReader(bundle))
	if err != nil {
		return err
	}
	defer gz.Close()
	tr := tar.NewReader(gz)
	var total int64
	files := 0
	for {
		h, err := tr.Next()
		if errors.Is(err, io.EOF) {
			return nil
		}
		if err != nil {
			return err
		}
		name := path.Clean(strings.TrimPrefix(h.Name, "./"))
		if name == "." {
			continue
		}
		if path.IsAbs(name) || name == ".." || strings.HasPrefix(name, "../") || strings.ContainsAny(name, `\:`) {
			return fmt.Errorf("unsafe path %q", h.Name)
		}
		target := filepath.Join(dir, filepath.FromSlash(name))
		switch h.Typeflag {
		case tar.TypeDir:
			if err := os.MkdirAll(target, 0o755); err != nil {
				return err
			}
		case tar.TypeReg:
			files++
			total += h.Size
			if files > maxFiles || total > maxUnpacked {
				return errors.New("the bundle is larger than a plugin should be")
			}
			if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
				return err
			}
			mode := os.FileMode(0o644)
			if h.Mode&0o111 != 0 {
				mode = 0o755
			}
			out, err := os.OpenFile(target, os.O_CREATE|os.O_EXCL|os.O_WRONLY, mode)
			if err != nil {
				return err
			}
			_, err = io.Copy(out, io.LimitReader(tr, h.Size))
			if cerr := out.Close(); err == nil {
				err = cerr
			}
			if err != nil {
				return err
			}
		default:
			return fmt.Errorf("%q is not a plain file or folder", h.Name)
		}
	}
}
