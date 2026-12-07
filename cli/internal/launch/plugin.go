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
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path"
	"path/filepath"
	"strings"

	"github.com/estephanbe/pathcreators/cli/internal/release"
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
	// receiptJS records what Creator installed: the bundle's checksum and each file's, so
	// setup can tell a damaged or different plugin from the expected one (E09.S1). It sits
	// beside the marketplace manifest, outside the plugin folder Claude Code loads.
	receiptJS = ".claude-plugin/faithtech-installed.json"
)

// PluginReceipt is what Creator installed into its plugin folder.
type PluginReceipt struct {
	Version string            `json:"version"`
	SHA256  string            `json:"bundle_sha256"`
	Files   map[string]string `json:"files"` // slash path inside the plugin folder -> sha256
}

// RecordInstall writes the receipt for the plugin now in creatorDir: version, the checksum of
// the bundle it came from, and a checksum of every file in it.
func RecordInstall(creatorDir, version, bundleSHA256 string) error {
	files, err := hashTree(PluginDir(creatorDir))
	if err != nil {
		return err
	}
	data, err := json.MarshalIndent(PluginReceipt{Version: version, SHA256: bundleSHA256, Files: files}, "", "  ")
	if err != nil {
		return err
	}
	dir := filepath.Join(MarketplaceDir(creatorDir), ".claude-plugin")
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	return writeAtomic(filepath.Join(MarketplaceDir(creatorDir), filepath.FromSlash(receiptJS)), append(data, '\n'), 0o600)
}

func hashTree(root string) (map[string]string, error) {
	files := map[string]string{}
	err := filepath.WalkDir(root, func(p string, d os.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if d.IsDir() {
			return nil
		}
		if !d.Type().IsRegular() {
			return fmt.Errorf("%s is not a plain file", p)
		}
		if len(files) >= maxFiles {
			return errors.New("the plugin folder holds more files than a plugin should")
		}
		data, err := os.ReadFile(p)
		if err != nil {
			return err
		}
		rel, err := filepath.Rel(root, p)
		if err != nil {
			return err
		}
		sum := sha256.Sum256(data)
		files[filepath.ToSlash(rel)] = hex.EncodeToString(sum[:])
		return nil
	})
	return files, err
}

// PluginIntact reports whether the plugin in creatorDir is exactly what Creator installed
// from ref's bundle: a receipt for ref's version (and ref's checksum, when ref has one), and
// every file as it was installed, none missing, none changed, none added. If not, why says
// what is wrong, in plain words. A plugin without a receipt (installed by an older Creator)
// can't be checked, so it counts as not intact: setup installs it again once.
func PluginIntact(creatorDir string, ref PluginRef) (ok bool, why string) {
	data, err := os.ReadFile(filepath.Join(MarketplaceDir(creatorDir), filepath.FromSlash(receiptJS)))
	if err != nil {
		return false, "it can't be checked (no record of what was installed)"
	}
	var rec PluginReceipt
	if json.Unmarshal(data, &rec) != nil || rec.Version != ref.Version || len(rec.Files) == 0 {
		return false, "its record of what was installed doesn't match"
	}
	if ref.SHA256 != "" && !strings.EqualFold(rec.SHA256, ref.SHA256) {
		return false, "it came from a different bundle than tonight's"
	}
	have, err := hashTree(PluginDir(creatorDir))
	if err != nil {
		return false, "its files can't be read"
	}
	for name, sum := range rec.Files {
		got, present := have[name]
		switch {
		case !present:
			return false, name + " is missing"
		case got != sum:
			return false, name + " was changed"
		}
	}
	for name := range have {
		if _, known := rec.Files[name]; !known {
			return false, name + " isn't part of it"
		}
	}
	return true, ""
}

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
// goes back to an older plugin, unless the event explicitly pins that older version. A version
// that isn't a release number can't be compared, so it could be an older one: it replaces a
// versioned plugin only when the event pins it (F-18).
func WantsPlugin(have string, ref PluginRef) bool {
	switch {
	case ref.Version == "" || have == ref.Version:
		return false
	case have == "":
		return true
	case release.Older(ref.Version, have) && !ref.EventPinned:
		return false
	case !release.Valid(ref.Version) && release.Valid(have) && !ref.EventPinned:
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
	if err := WriteMarketplace(creatorDir, version); err != nil {
		return err
	}
	sum := sha256.Sum256(bundle)
	return RecordInstall(creatorDir, version, hex.EncodeToString(sum[:]))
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
			"description": "FaithTech PathCreators: voice, welcome, purpose reminders, the FaithTech skill, /team-status and /help-me.",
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
