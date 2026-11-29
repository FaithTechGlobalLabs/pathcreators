package keychain

import (
	"errors"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

// fakeBackend is an in-memory OS credential store; broken makes every call fail
// the way a Linux box without a Secret Service does.
type fakeBackend struct {
	items  map[string]string
	broken bool
}

var errNoDBus = errors.New("the name org.freedesktop.secrets was not provided by any .service files")

func newFake() *fakeBackend { return &fakeBackend{items: map[string]string{}} }

func (f *fakeBackend) Set(s, u, p string) error {
	if f.broken {
		return errNoDBus
	}
	f.items[s+"/"+u] = p
	return nil
}

func (f *fakeBackend) Get(s, u string) (string, error) {
	if f.broken {
		return "", errNoDBus
	}
	p, ok := f.items[s+"/"+u]
	if !ok {
		return "", ErrNotFound
	}
	return p, nil
}

func (f *fakeBackend) Delete(s, u string) error {
	if f.broken {
		return errNoDBus
	}
	if _, ok := f.items[s+"/"+u]; !ok {
		return ErrNotFound
	}
	delete(f.items, s+"/"+u)
	return nil
}

func store(t *testing.T, b Backend, mode string) *Store {
	t.Helper()
	t.Setenv(EnvStore, mode)
	return New(filepath.Join(t.TempDir(), "pathcreators"), "linux").WithBackend(b)
}

func TestKeychainFirst(t *testing.T) {
	b := newFake()
	s := store(t, b, "")
	kind, err := s.Set("https://pc.example", "secret-1")
	if err != nil || kind != KindKeychain {
		t.Fatalf("Set = %v, %v; want keychain", kind, err)
	}
	if _, err := os.Stat(s.FilePath()); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("no file should be written when the keychain works (stat err %v)", err)
	}
	got, kind, err := s.Get("https://pc.example")
	if err != nil || got != "secret-1" || kind != KindKeychain {
		t.Fatalf("Get = %q, %v, %v", got, kind, err)
	}
	if err := s.Delete("https://pc.example"); err != nil {
		t.Fatal(err)
	}
	if _, _, err := s.Get("https://pc.example"); !errors.Is(err, ErrNotFound) {
		t.Fatalf("after Delete, Get err = %v; want ErrNotFound", err)
	}
	if err := s.Delete("https://pc.example"); err != nil {
		t.Fatalf("deleting twice should be fine: %v", err)
	}
}

func TestFileFallbackWhenThereIsNoKeychain(t *testing.T) {
	b := newFake()
	b.broken = true
	s := store(t, b, "")
	kind, err := s.Set("https://pc.example", "secret-2")
	if err != nil || kind != KindFile {
		t.Fatalf("Set = %v, %v; want the file fallback", kind, err)
	}
	if runtime.GOOS != "windows" {
		info, err := os.Stat(s.FilePath())
		if err != nil {
			t.Fatal(err)
		}
		if info.Mode().Perm() != 0o600 {
			t.Errorf("credentials file mode = %v, want 0600", info.Mode().Perm())
		}
		dir, _ := os.Stat(filepath.Dir(s.FilePath()))
		if dir.Mode().Perm() != 0o700 {
			t.Errorf("folder mode = %v, want 0700", dir.Mode().Perm())
		}
	}
	got, kind, err := s.Get("https://pc.example")
	if err != nil || got != "secret-2" || kind != KindFile {
		t.Fatalf("Get = %q, %v, %v", got, kind, err)
	}
	if !strings.Contains(s.Describe(KindFile), "only you can read it") {
		t.Errorf("Describe(file) = %q", s.Describe(KindFile))
	}
	// A second account shares the file; deleting one keeps the other.
	if _, err := s.Set("http://127.0.0.1:58173", "dev"); err != nil {
		t.Fatal(err)
	}
	if err := s.Delete("https://pc.example"); err != nil {
		t.Fatal(err)
	}
	if got, _, _ := s.Get("http://127.0.0.1:58173"); got != "dev" {
		t.Fatalf("other account lost: %q", got)
	}
	if err := s.Delete("http://127.0.0.1:58173"); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(s.FilePath()); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("the file should be removed once it is empty")
	}
}

func TestMovingToTheKeychainRemovesTheFileCopy(t *testing.T) {
	b := newFake()
	b.broken = true
	s := store(t, b, "")
	if _, err := s.Set("acct", "old"); err != nil {
		t.Fatal(err)
	}
	b.broken = false // a keyring became available
	if kind, err := s.Set("acct", "new"); err != nil || kind != KindKeychain {
		t.Fatalf("Set = %v, %v", kind, err)
	}
	if _, err := os.Stat(s.FilePath()); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("the old file copy should be gone")
	}
}

func TestStoreModes(t *testing.T) {
	b := newFake()
	s := store(t, b, "file")
	if kind, err := s.Set("acct", "x"); err != nil || kind != KindFile {
		t.Fatalf("file mode Set = %v, %v", kind, err)
	}
	if len(b.items) != 0 {
		t.Fatal("file mode must not touch the keychain")
	}

	broken := newFake()
	broken.broken = true
	strict := store(t, broken, "keychain")
	if _, err := strict.Set("acct", "x"); err == nil || !strings.Contains(err.Error(), "your system keyring") {
		t.Fatalf("keychain mode must refuse the fallback, got %v", err)
	}
	if _, err := os.Stat(strict.FilePath()); !errors.Is(err, os.ErrNotExist) {
		t.Fatal("keychain mode must not write the file")
	}
}

func TestDamagedFileIsReported(t *testing.T) {
	b := newFake()
	b.broken = true
	s := store(t, b, "")
	if err := os.MkdirAll(filepath.Dir(s.FilePath()), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(s.FilePath(), []byte("{not json"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, _, err := s.Get("acct"); err == nil || !strings.Contains(err.Error(), "damaged") {
		t.Fatalf("Get err = %v; want a damaged-file message", err)
	}
}

func TestKeychainNames(t *testing.T) {
	for goos, want := range map[string]string{"darwin": "the macOS Keychain", "windows": "Windows Credential Manager", "linux": "your system keyring"} {
		if got := KeychainName(goos); got != want {
			t.Errorf("KeychainName(%s) = %q, want %q", goos, got, want)
		}
	}
}
