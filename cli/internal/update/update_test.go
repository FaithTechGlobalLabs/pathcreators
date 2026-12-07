package update

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/release"
)

var (
	keyOnce sync.Once
	keys    [2]*rsa.PrivateKey
)

func testKeys() (*rsa.PrivateKey, *rsa.PrivateKey) {
	keyOnce.Do(func() {
		for i := range keys {
			k, err := rsa.GenerateKey(rand.Reader, 3072)
			if err != nil {
				panic(err)
			}
			keys[i] = k
		}
	})
	return keys[0], keys[1]
}

// server is a PathCreators server with a signed Creator release (the E06.S1 layout).
type server struct {
	srv            *httptest.Server
	served         string // the version /api/creator/release names
	signedVersion  string
	binary         []byte
	servedBinary   []byte // what the download returns (tampering)
	signer         *rsa.PrivateKey
	trusted        *rsa.PrivateKey
	releaseMissing bool
}

func newServer(t *testing.T, version string) *server {
	t.Helper()
	good, _ := testKeys()
	s := &server{served: version, signedVersion: version, binary: []byte("new creator " + version), signer: good, trusted: good}
	s.srv = httptest.NewServer(http.HandlerFunc(s.handle))
	t.Cleanup(s.srv.Close)
	return s
}

func (s *server) handle(w http.ResponseWriter, r *http.Request) {
	name := BinaryName("linux", "amd64")
	sum := sha256.Sum256(s.binary)
	sums := fmt.Sprintf("version %s\n%s  %s\n", s.signedVersion, hex.EncodeToString(sum[:]), name)
	switch r.URL.Path {
	case "/api/creator/release":
		if s.releaseMissing {
			http.NotFound(w, r)
			return
		}
		fmt.Fprintf(w, `{"available": true, "version": %q}`, s.served)
	case "/api/creator/signing-key.pem":
		der, _ := x509.MarshalPKIXPublicKey(&s.trusted.PublicKey)
		fmt.Fprint(w, base64.StdEncoding.EncodeToString(der))
	case "/api/creator/download/SHA256SUMS":
		fmt.Fprint(w, sums)
	case "/api/creator/download/SHA256SUMS.sig":
		d := sha256.Sum256([]byte(sums))
		sig, _ := rsa.SignPKCS1v15(rand.Reader, s.signer, crypto.SHA256, d[:])
		_, _ = w.Write(sig)
	case "/api/creator/download/" + name:
		if s.servedBinary != nil {
			_, _ = w.Write(s.servedBinary)
			return
		}
		_, _ = w.Write(s.binary)
	default:
		http.NotFound(w, r)
	}
}

func newUpdater(t *testing.T, s *server) (*Updater, string) {
	t.Helper()
	exe := filepath.Join(t.TempDir(), "creator")
	if err := os.WriteFile(exe, []byte("old creator"), 0o755); err != nil {
		t.Fatal(err)
	}
	f := release.NewFetcher(s.srv.URL, "test")
	f.Warn = io.Discard // a local test server: the development exception applies
	return &Updater{
		Fetcher: f,
		Exe:     exe,
		Current: "1.0.0",
		GOOS:    "linux",
		GOARCH:  "amd64",
		RunVersion: func(_ context.Context, path string) (string, error) {
			data, err := os.ReadFile(path)
			if err != nil {
				return "", err
			}
			v := strings.TrimPrefix(string(data), "new creator ")
			return "creator " + v + " (commit x, built y) linux/amd64\n", nil
		},
	}, exe
}

func contents(t *testing.T, path string) string {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return string(data)
}

func TestUpdateReplacesTheProgramAfterEveryCheck(t *testing.T) {
	s := newServer(t, "1.1.0")
	u, exe := newUpdater(t, s)
	plan, err := u.Check(context.Background())
	if err != nil || plan.UpToDate() || plan.Version != "1.1.0" {
		t.Fatalf("%+v %v", plan, err)
	}
	if err := u.Apply(context.Background(), plan); err != nil {
		t.Fatal(err)
	}
	if got := contents(t, exe); got != "new creator 1.1.0" {
		t.Fatal(got)
	}
	if info, _ := os.Stat(exe); info.Mode().Perm() != 0o755 {
		t.Fatalf("mode %v", info.Mode())
	}
	entries, _ := os.ReadDir(filepath.Dir(exe))
	if len(entries) != 1 {
		t.Fatalf("leftovers next to creator: %v", entries)
	}
	u.Current = "1.1.0"
	if plan, _ := u.Check(context.Background()); !plan.UpToDate() {
		t.Fatal("up to date now")
	}
}

func TestUpdateRefusesAndChangesNothing(t *testing.T) {
	_, other := testKeys()
	cases := map[string]func(s *server){
		"tampered binary":       func(s *server) { s.servedBinary = []byte("evil") },
		"another key's sums":    func(s *server) { s.signer = other },
		"replayed older sums":   func(s *server) { s.signedVersion = "1.0.5" },
		"binary isn't that one": func(s *server) { s.binary = []byte("new creator 0.9.0") },
	}
	for name, breakIt := range cases {
		t.Run(name, func(t *testing.T) {
			s := newServer(t, "1.1.0")
			breakIt(s)
			u, exe := newUpdater(t, s)
			plan, err := u.Check(context.Background())
			if err != nil {
				t.Fatal(err)
			}
			if err := u.Apply(context.Background(), plan); err == nil {
				t.Fatal("updated anyway")
			}
			if got := contents(t, exe); got != "old creator" {
				t.Fatalf("the program changed: %q", got)
			}
			if entries, _ := os.ReadDir(filepath.Dir(exe)); len(entries) != 1 {
				t.Fatalf("leftovers: %v", entries)
			}
		})
	}
}

func TestBadSignatureIsNamed(t *testing.T) {
	_, other := testKeys()
	s := newServer(t, "1.1.0")
	s.signer = other
	u, _ := newUpdater(t, s)
	plan, _ := u.Check(context.Background())
	if err := u.Apply(context.Background(), plan); !errors.Is(err, release.ErrBadSignature) {
		t.Fatal(err)
	}
}

func TestNoReleaseOnTheServer(t *testing.T) {
	s := newServer(t, "1.1.0")
	s.releaseMissing = true
	u, _ := newUpdater(t, s)
	plan, err := u.Check(context.Background())
	if err != nil || plan.Available || !plan.UpToDate() {
		t.Fatalf("%+v %v", plan, err)
	}
}

func TestWindowsKeepsTheOldProgramAsideUntilTheNextUpdate(t *testing.T) {
	u, exe := newUpdater(t, newServer(t, "1.1.0"))
	u.GOOS = "windows" // the replace path: a running program can't be overwritten there
	if err := u.install(context.Background(), []byte("new creator 1.1.0"), "1.1.0"); err != nil {
		t.Fatal(err)
	}
	if got := contents(t, exe); got != "new creator 1.1.0" {
		t.Fatal(got)
	}
	if got := contents(t, exe+".old"); got != "old creator" {
		t.Fatal("the old program is kept aside until the next update")
	}
	if err := u.install(context.Background(), []byte("new creator 1.2.0"), "1.2.0"); err != nil {
		t.Fatal(err)
	}
	if got := contents(t, exe+".old"); got != "new creator 1.1.0" {
		t.Fatal(got)
	}
}

func TestUpdateRefusesADowngradeUnlessAllowed(t *testing.T) {
	s := newServer(t, "0.9.0")
	u, exe := newUpdater(t, s)
	plan, err := u.Check(context.Background())
	if err != nil || !plan.Downgrade() || plan.UpToDate() {
		t.Fatalf("%+v %v", plan, err)
	}
	if err := u.Apply(context.Background(), plan); !errors.Is(err, ErrDowngrade) {
		t.Fatalf("downgrade: %v", err)
	}
	if got := contents(t, exe); got != "old creator" {
		t.Fatal(got)
	}
	u.AllowDowngrade = true
	if err := u.Apply(context.Background(), plan); err != nil {
		t.Fatal(err)
	}
	if got := contents(t, exe); got != "new creator 0.9.0" {
		t.Fatal(got)
	}
	// A development build (no comparable version) is never called a downgrade.
	if (Plan{Available: true, Current: "0.0.0-dev", Version: "1.0.0"}).Downgrade() {
		t.Fatal("dev build")
	}
}

func TestUpdateRefusesWithoutABuiltInKeyFromARemoteServer(t *testing.T) {
	s := newServer(t, "1.1.0")
	u, exe := newUpdater(t, s)
	plan, _ := u.Check(context.Background())
	u.Fetcher = release.NewFetcher("https://pathcreators.example.org", "test")
	u.Fetcher.DevBuild = false
	if err := u.Apply(context.Background(), plan); !errors.Is(err, release.ErrNoTrustedKey) {
		t.Fatalf("release build, remote server, no key: %v", err)
	}
	if got := contents(t, exe); got != "old creator" {
		t.Fatal(got)
	}
}

// F-18: a release build can't tell whether a version that isn't a release number is older,
// so it refuses it, even with --allow-downgrade. A development build takes it.
func TestReleaseBuildRefusesAVersionThatIsntAReleaseNumber(t *testing.T) {
	s := newServer(t, "abc1234")
	u, exe := newUpdater(t, s)
	plan, err := u.Check(context.Background())
	if err != nil || plan.Version != "abc1234" || !plan.Unversioned() {
		t.Fatalf("%+v %v", plan, err)
	}
	u.AllowDowngrade = true
	if err := u.Apply(context.Background(), plan); !errors.Is(err, ErrNotAVersion) {
		t.Fatalf("release build, unversioned target: %v", err)
	}
	if got := contents(t, exe); got != "old creator" {
		t.Fatal(got)
	}
	u.Current, plan.Current = "0.0.0-dev", "0.0.0-dev"
	if plan.Unversioned() {
		t.Fatal("a development build may take any version")
	}
	if err := u.Apply(context.Background(), plan); err != nil {
		t.Fatal(err)
	}
	if got := contents(t, exe); got != "new creator abc1234" {
		t.Fatal(got)
	}
}
