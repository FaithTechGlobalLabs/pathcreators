// Package keychain keeps Creator's secrets (the builder token) in the
// operating system's credential store, with a file fallback.
//
// Where a secret goes:
//
//   - macOS: the login Keychain. Windows: Credential Manager. Linux: the
//     Secret Service (GNOME Keyring, KWallet) over D-Bus. All through
//     github.com/zalando/go-keyring.
//   - When there is no credential store (a headless Linux server, a container,
//     WSL without a keyring), the file credentials.json in Creator's config
//     folder (see package config), readable only by you (mode 0600, in a
//     0700 folder). Creator says so when it saves there.
//
// Set CREATOR_CREDENTIAL_STORE=file to always use the file, or =keychain to
// refuse the fallback.
//
// OS credential stores can't list what an app saved, so the names (never the secrets) of the
// accounts saved there are also kept in accounts.json next to credentials.json. That is how
// "creator uninstall" finds every token to remove (Accounts).
package keychain

import (
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"slices"
	"sort"
	"sync"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/zalando/go-keyring"
)

// Service is the name entries are saved under in the OS credential store.
const Service = "PathCreators Creator"

// FileName is the fallback file, inside the folder given to New.
const FileName = "credentials.json"

// IndexFileName lists the accounts saved in the OS credential store (names only).
const IndexFileName = "accounts.json"

// EnvStore picks the store: "file", "keychain" or empty (keychain, then file).
const EnvStore = "CREATOR_CREDENTIAL_STORE"

// ErrNotFound means nothing is saved for that account.
var ErrNotFound = errors.New("no saved credential")

// ErrMayRemain means Delete couldn't confirm the secret is gone from the OS credential store
// (it answered with an error other than "not found"). The account stays in accounts.json so a
// later run can try again.
var ErrMayRemain = errors.New("may remain in the keychain")

// ErrDamaged means the credentials file (or accounts.json) can't be read.
var ErrDamaged = errors.New("damaged")

// Kind says where a secret was found or saved.
type Kind string

const (
	// KindKeychain is the operating system's credential store.
	KindKeychain Kind = "keychain"
	// KindFile is the fallback file.
	KindFile Kind = "file"
)

// Describe names the store for a person: "the macOS Keychain", "a file ...".
func (s *Store) Describe(k Kind) string {
	if k == KindFile {
		return fmt.Sprintf("the file %s (only you can read it)", s.FilePath())
	}
	return KeychainName(s.goos)
}

// KeychainName is the friendly name of the OS credential store.
func KeychainName(goos string) string {
	switch goos {
	case "darwin":
		return "the macOS Keychain"
	case "windows":
		return "Windows Credential Manager"
	default:
		return "your system keyring"
	}
}

// Backend is the OS credential store. go-keyring satisfies it; tests use a fake.
type Backend interface {
	Set(service, user, password string) error
	Get(service, user string) (string, error)
	Delete(service, user string) error
}

type goKeyring struct{}

func (goKeyring) Set(s, u, p string) error        { return keyring.Set(s, u, p) }
func (goKeyring) Get(s, u string) (string, error) { return keyring.Get(s, u) }
func (goKeyring) Delete(s, u string) error        { return keyring.Delete(s, u) }
func isNotFound(err error) bool {
	return errors.Is(err, keyring.ErrNotFound) || errors.Is(err, ErrNotFound)
}

var _ Backend = goKeyring{}

// Store saves secrets by account name (Creator uses the server address).
type Store struct {
	dir     string
	mode    string
	goos    string
	backend Backend
	mu      sync.Mutex
}

// New returns a store whose fallback file lives in dir. goos is
// runtime.GOOS (a parameter so tests can pretend).
func New(dir, goos string) *Store {
	return &Store{dir: dir, mode: os.Getenv(EnvStore), goos: goos, backend: goKeyring{}}
}

// WithBackend replaces the OS credential store (tests).
func (s *Store) WithBackend(b Backend) *Store {
	s.backend = b
	return s
}

// FilePath is where the fallback file is.
func (s *Store) FilePath() string { return filepath.Join(s.dir, FileName) }

func (s *Store) useKeychain() bool { return s.mode != string(KindFile) }
func (s *Store) useFile() bool     { return s.mode != string(KindKeychain) }

// Set saves secret for account and says where it went. It tries the OS
// credential store first and falls back to the file only if that fails.
func (s *Store) Set(account, secret string) (Kind, error) {
	var keychainErr error
	if s.useKeychain() {
		if keychainErr = s.backend.Set(Service, account, secret); keychainErr == nil {
			_ = s.deleteFromFile(account) // never leave an old copy behind
			_ = s.index(account, true)    // best effort: uninstall also tries the usual names
			return KindKeychain, nil
		}
	}
	if !s.useFile() {
		return "", fmt.Errorf("could not save to %s: %w", KeychainName(s.goos), keychainErr)
	}
	if err := s.writeFile(account, secret); err != nil {
		if keychainErr != nil {
			return "", fmt.Errorf("could not save to %s (%v) or to %s: %w", KeychainName(s.goos), keychainErr, s.FilePath(), err)
		}
		return "", err
	}
	return KindFile, nil
}

// Get returns the secret for account and where it was found, or ErrNotFound.
func (s *Store) Get(account string) (string, Kind, error) {
	if s.useKeychain() {
		secret, err := s.backend.Get(Service, account)
		if err == nil {
			return secret, KindKeychain, nil
		}
		if !isNotFound(err) && (!s.useFile() || s.indexed(account)) {
			// Off-limits fallback, or Creator knows it saved this account there: the
			// keychain's answer matters, so a failure isn't "not found".
			return "", "", fmt.Errorf("could not read %s: %w", KeychainName(s.goos), err)
		}
	}
	if s.useFile() {
		entries, err := s.readFile()
		if err != nil {
			return "", "", err
		}
		if secret, ok := entries[account]; ok {
			return secret, KindFile, nil
		}
	}
	return "", "", ErrNotFound
}

// Delete removes account from both stores. Missing entries are not an error. Only "deleted"
// or "not found" count as gone from the OS credential store: any other answer for an account
// Creator knows it saved there (accounts.json), or when the file fallback is off, is an
// ErrMayRemain error, and the account stays listed. (Without a keychain at all, an account
// that was never saved there is simply not there.)
func (s *Store) Delete(account string) error {
	var errs []error
	keychainGone := true
	if s.useKeychain() {
		if err := s.backend.Delete(Service, account); err != nil && !isNotFound(err) {
			keychainGone = false
			if !s.useFile() || s.indexed(account) {
				errs = append(errs, fmt.Errorf("%w (%s: %v)", ErrMayRemain, KeychainName(s.goos), err))
			}
		}
	}
	if err := s.deleteFromFile(account); err != nil {
		errs = append(errs, err)
	}
	if keychainGone && len(errs) == 0 {
		if err := s.index(account, false); err != nil {
			errs = append(errs, err)
		}
	}
	return errors.Join(errs...)
}

// Accounts lists every account this store knows it saved: the names in accounts.json and the
// entries in credentials.json. A damaged file is reported, with whatever could be read.
func (s *Store) Accounts() ([]string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	seen := map[string]bool{}
	var errs []error
	names, err := s.readIndexLocked()
	if err != nil {
		errs = append(errs, err)
	}
	for _, n := range names {
		seen[n] = true
	}
	entries, err := s.readFileLocked()
	if err != nil {
		errs = append(errs, err)
	}
	for n := range entries {
		seen[n] = true
	}
	out := make([]string, 0, len(seen))
	for n := range seen {
		out = append(out, n)
	}
	sort.Strings(out)
	return out, errors.Join(errs...)
}

// Probe asks the OS credential store for an entry that never exists, to find out whether
// it answers at all. It changes nothing. nil means it works.
func (s *Store) Probe() error {
	_, err := s.backend.Get(Service, "creator-doctor-probe")
	if err == nil || isNotFound(err) {
		return nil
	}
	return err
}

// Mode is the CREATOR_CREDENTIAL_STORE setting: "file", "keychain" or "".
func (s *Store) Mode() string { return s.mode }

func (s *Store) indexPath() string { return filepath.Join(s.dir, IndexFileName) }

// indexed reports whether accounts.json lists account (a damaged list counts as yes: unsure).
func (s *Store) indexed(account string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	names, err := s.readIndexLocked()
	return err != nil || slices.Contains(names, account)
}

func (s *Store) readIndexLocked() ([]string, error) {
	data, err := os.ReadFile(s.indexPath())
	if errors.Is(err, fs.ErrNotExist) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	var names []string
	if err := json.Unmarshal(data, &names); err != nil {
		return nil, fmt.Errorf("%s is %w: %v", s.indexPath(), ErrDamaged, err)
	}
	return names, nil
}

// index adds account to accounts.json (or removes it); an empty list removes the file.
func (s *Store) index(account string, add bool) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	names, err := s.readIndexLocked()
	if err != nil && add {
		names = nil // rebuild a damaged index rather than refuse to sign in
	} else if err != nil {
		return nil // nothing reliable to remove from; uninstall deletes the folder anyway
	}
	kept := names[:0]
	for _, n := range names {
		if n != account {
			kept = append(kept, n)
		}
	}
	if add {
		kept = append(kept, account)
	}
	if len(kept) == 0 {
		if err := os.Remove(s.indexPath()); err != nil && !errors.Is(err, fs.ErrNotExist) {
			return err
		}
		return nil
	}
	if !add && len(kept) == len(names) {
		return nil
	}
	data, _ := json.MarshalIndent(kept, "", "  ")
	return s.writeLocked(s.indexPath(), ".accounts-*.tmp", data)
}

func (s *Store) readFile() (map[string]string, error) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.readFileLocked()
}

func (s *Store) readFileLocked() (map[string]string, error) {
	data, err := os.ReadFile(s.FilePath())
	if errors.Is(err, fs.ErrNotExist) {
		return map[string]string{}, nil
	}
	if err != nil {
		return nil, err
	}
	entries := map[string]string{}
	if len(data) > 0 {
		if err := json.Unmarshal(data, &entries); err != nil {
			return nil, fmt.Errorf("%s is %w; delete it and sign in again: %v", s.FilePath(), ErrDamaged, err)
		}
	}
	return entries, nil
}

func (s *Store) writeFile(account, secret string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	entries, err := s.readFileLocked()
	if err != nil {
		return err
	}
	entries[account] = secret
	return s.saveLocked(entries)
}

func (s *Store) deleteFromFile(account string) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	entries, err := s.readFileLocked()
	if err != nil {
		return err
	}
	if _, ok := entries[account]; !ok {
		return nil
	}
	delete(entries, account)
	if len(entries) == 0 {
		return os.Remove(s.FilePath())
	}
	return s.saveLocked(entries)
}

// saveLocked writes the file atomically with mode 0600 in a 0700 folder.
func (s *Store) saveLocked(entries map[string]string) error {
	data, err := json.MarshalIndent(entries, "", "  ")
	if err != nil {
		return err
	}
	return s.writeLocked(s.FilePath(), ".credentials-*.tmp", data)
}

// writeLocked writes path atomically with mode 0600 in a 0700 folder.
func (s *Store) writeLocked(path, pattern string, data []byte) error {
	if err := config.PrivateDir(s.dir); err != nil {
		return err
	}
	tmp, err := os.CreateTemp(s.dir, pattern)
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name()) // no-op after a successful rename
	if err := tmp.Chmod(0o600); err != nil {
		tmp.Close()
		return err
	}
	if _, err := tmp.Write(data); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), path)
}
