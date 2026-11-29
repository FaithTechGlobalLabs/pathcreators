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
package keychain

import (
	"encoding/json"
	"errors"
	"fmt"
	"io/fs"
	"os"
	"path/filepath"
	"sync"

	"github.com/faithtech/pathcreators/cli/internal/config"
	"github.com/zalando/go-keyring"
)

// Service is the name entries are saved under in the OS credential store.
const Service = "PathCreators Creator"

// FileName is the fallback file, inside the folder given to New.
const FileName = "credentials.json"

// EnvStore picks the store: "file", "keychain" or empty (keychain, then file).
const EnvStore = "CREATOR_CREDENTIAL_STORE"

// ErrNotFound means nothing is saved for that account.
var ErrNotFound = errors.New("no saved credential")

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
		if !isNotFound(err) && !s.useFile() {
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

// Delete removes account from both stores. Missing entries are not an error.
func (s *Store) Delete(account string) error {
	var errs []error
	if s.useKeychain() {
		if err := s.backend.Delete(Service, account); err != nil && !isNotFound(err) && !s.useFile() {
			errs = append(errs, err)
		}
	}
	if err := s.deleteFromFile(account); err != nil {
		errs = append(errs, err)
	}
	return errors.Join(errs...)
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
			return nil, fmt.Errorf("%s is damaged; delete it and sign in again: %w", s.FilePath(), err)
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
	if err := config.PrivateDir(s.dir); err != nil {
		return err
	}
	data, err := json.MarshalIndent(entries, "", "  ")
	if err != nil {
		return err
	}
	tmp, err := os.CreateTemp(s.dir, ".credentials-*.tmp")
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
	return os.Rename(tmp.Name(), s.FilePath())
}
