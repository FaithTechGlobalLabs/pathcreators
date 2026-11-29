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

func TestAccountsListsEverySavedSignIn(t *testing.T) {
	b := newFake()
	s := store(t, b, "")
	for _, acct := range []string{"https://b.example", "https://a.example"} {
		if _, err := s.Set(acct, "secret-"+acct); err != nil {
			t.Fatal(err)
		}
	}
	got, err := s.Accounts()
	if err != nil || strings.Join(got, ",") != "https://a.example,https://b.example" {
		t.Fatalf("accounts %v %v", got, err)
	}
	data, _ := os.ReadFile(filepath.Join(s.dir, IndexFileName))
	if strings.Contains(string(data), "secret") {
		t.Fatal("the index must hold names only")
	}
	if err := s.Delete("https://a.example"); err != nil {
		t.Fatal(err)
	}
	if got, _ := s.Accounts(); strings.Join(got, ",") != "https://b.example" {
		t.Fatalf("after delete %v", got)
	}
	if err := s.Delete("https://b.example"); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(s.dir, IndexFileName)); !os.IsNotExist(err) {
		t.Fatal("an empty index should be removed")
	}

	// File fallback entries are listed too, and a damaged index is reported, not fatal.
	b.broken = true
	if _, err := s.Set("https://c.example", "x"); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(s.dir, IndexFileName), []byte("{nope"), 0o600); err != nil {
		t.Fatal(err)
	}
	got, err = s.Accounts()
	if err == nil || strings.Join(got, ",") != "https://c.example" {
		t.Fatalf("damaged index: %v %v", got, err)
	}
}

func TestProbeChangesNothing(t *testing.T) {
	b := newFake()
	s := store(t, b, "")
	if err := s.Probe(); err != nil || len(b.items) != 0 {
		t.Fatalf("probe: %v, items %v", err, b.items)
	}
	b.broken = true
	if err := s.Probe(); err == nil {
		t.Fatal("a broken keychain should fail the probe")
	}
}

func TestDeleteOnlyCountsDeletedOrNotFound(t *testing.T) {
	b := newFake()
	s := store(t, b, "")
	if _, err := s.Set("https://pc.example", "secret"); err != nil {
		t.Fatal(err)
	}
	b.broken = true // the keychain answers with an error now
	err := s.Delete("https://pc.example")
	if !errors.Is(err, ErrMayRemain) || !strings.Contains(err.Error(), "your system keyring") {
		t.Fatalf("Delete = %v, want ErrMayRemain", err)
	}
	if got, _ := s.Accounts(); strings.Join(got, ",") != "https://pc.example" {
		t.Fatalf("the account must stay listed for a retry: %v", got)
	}
	b.broken = false
	if err := s.Delete("https://pc.example"); err != nil {
		t.Fatalf("retry: %v", err)
	}
	if got, _ := s.Accounts(); len(got) != 0 || len(b.items) != 0 {
		t.Fatalf("after retry: %v %v", got, b.items)
	}
	// Without a keychain, an account never saved there isn't an error.
	b.broken = true
	if err := s.Delete("https://never-saved.example"); err != nil {
		t.Fatalf("never saved: %v", err)
	}
}
