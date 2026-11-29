package release

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"encoding/pem"
	"errors"
	"fmt"
	"net/http"
	"net/http/httptest"
	"strings"
	"sync"
	"testing"
)

var (
	keyOnce sync.Once
	keys    [2]*rsa.PrivateKey
)

// testKeys are made once per run (3072-bit keys take a moment); never fixed values.
func testKeys(t *testing.T) (*rsa.PrivateKey, *rsa.PrivateKey) {
	t.Helper()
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

func sign(t *testing.T, k *rsa.PrivateKey, data []byte) []byte {
	t.Helper()
	d := sha256.Sum256(data)
	sig, err := rsa.SignPKCS1v15(rand.Reader, k, crypto.SHA256, d[:])
	if err != nil {
		t.Fatal(err)
	}
	return sig
}

func sumsFor(version string, files map[string][]byte) []byte {
	var b strings.Builder
	fmt.Fprintf(&b, "version %s\n", version)
	for name, data := range files {
		d := sha256.Sum256(data)
		fmt.Fprintf(&b, "%s  %s\n", hex.EncodeToString(d[:]), name)
	}
	return []byte(b.String())
}

func publicB64(t *testing.T, k *rsa.PrivateKey) string {
	t.Helper()
	der, err := x509.MarshalPKIXPublicKey(&k.PublicKey)
	if err != nil {
		t.Fatal(err)
	}
	return base64.StdEncoding.EncodeToString(der)
}

func TestVerifyAcceptsOnlyTheTrustedKeysSignature(t *testing.T) {
	good, other := testKeys(t)
	sums := sumsFor("1.2.0", map[string][]byte{"creator_linux_amd64": []byte("binary")})
	s, err := Verify(&good.PublicKey, sums, sign(t, good, sums))
	if err != nil || s.Version != "1.2.0" {
		t.Fatalf("good signature: %v %+v", err, s)
	}
	if err := s.Check("creator_linux_amd64", []byte("binary")); err != nil {
		t.Fatal(err)
	}
	if err := s.Check("creator_linux_amd64", []byte("tampered")); !errors.Is(err, ErrChecksum) {
		t.Fatalf("tampered file: %v", err)
	}
	if err := s.Check("other", []byte("binary")); err == nil {
		t.Fatal("a file outside the release passed")
	}
	if _, err := Verify(&good.PublicKey, sums, sign(t, other, sums)); !errors.Is(err, ErrBadSignature) {
		t.Fatalf("another key's signature: %v", err)
	}
	swapped := append([]byte{}, sums...)
	swapped[len("version 1.2.0\n")] ^= 1
	if _, err := Verify(&good.PublicKey, swapped, sign(t, good, sums)); !errors.Is(err, ErrBadSignature) {
		t.Fatalf("edited sums: %v", err)
	}
}

func TestParseKey(t *testing.T) {
	good, _ := testKeys(t)
	b64 := publicB64(t, good)
	if _, err := ParseKey(b64); err != nil {
		t.Fatal(err)
	}
	der, _ := base64.StdEncoding.DecodeString(b64)
	pemText := string(pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: der}))
	if _, err := ParseKey(pemText); err != nil {
		t.Fatal(err)
	}
	small, _ := rsa.GenerateKey(rand.Reader, 1024)
	if _, err := ParseKey(publicB64(t, small)); err == nil {
		t.Fatal("a 1024-bit key was accepted")
	}
	if _, err := ParseKey("not a key"); err == nil {
		t.Fatal("garbage accepted")
	}
}

func TestParseSumsRejectsOddLines(t *testing.T) {
	for _, text := range []string{"", "abc  file\n", "version 1\nnot a sum line\n", "version 1\n" + strings.Repeat("a", 64) + "  ../escape\n"} {
		if _, err := ParseSums([]byte(text)); err == nil {
			t.Errorf("accepted %q", text)
		}
	}
}

func TestFetcherTrustsTheBuiltInKeyFirstAndStaysOnTheServer(t *testing.T) {
	good, other := testKeys(t)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/api/creator/signing-key.pem" {
			fmt.Fprint(w, publicB64(t, other))
			return
		}
		http.NotFound(w, r)
	}))
	defer srv.Close()
	f := NewFetcher(srv.URL, "test")
	f.DevBuild = false // as a release build would be
	var warned strings.Builder
	f.Warn = &warned
	k, err := f.TrustedKey(context.Background())
	if err != nil || k.N.Cmp(other.N) != 0 {
		t.Fatalf("without a built-in key, a server on this computer may give it: %v", err)
	}
	if !strings.Contains(warned.String(), "the PathCreators server is on this computer") {
		t.Fatalf("the exception must be announced: %q", warned.String())
	}
	SigningKey = publicB64(t, good)
	t.Cleanup(func() { SigningKey = "" })
	if k, err = f.TrustedKey(context.Background()); err != nil || k.N.Cmp(good.N) != 0 {
		t.Fatalf("the built-in key must win: %v", err)
	}
	if _, err := f.Get(context.Background(), "https://elsewhere.example/x", 10); err == nil {
		t.Fatal("downloaded from another host")
	}
	if _, err := f.Get(context.Background(), "/missing", 10); !errors.Is(err, ErrNotFound) {
		t.Fatalf("404: %v", err)
	}
}

// rewrite sends every request to srv, whatever host it names (a remote server, in tests).
type rewrite struct{ srv *httptest.Server }

func (r rewrite) RoundTrip(req *http.Request) (*http.Response, error) {
	req = req.Clone(req.Context())
	req.URL.Scheme, req.URL.Host = "http", strings.TrimPrefix(r.srv.URL, "http://")
	return http.DefaultTransport.RoundTrip(req)
}

func TestWithoutABuiltInKeyARemoteServerIsNeverTrusted(t *testing.T) {
	_, other := testKeys(t)
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		fmt.Fprint(w, publicB64(t, other))
	}))
	defer srv.Close()
	f := NewFetcher("https://pathcreators.example.org", "test")
	f.HTTP.Transport = rewrite{srv}
	f.DevBuild = false
	var warned strings.Builder
	f.Warn = &warned
	if _, err := f.TrustedKey(context.Background()); !errors.Is(err, ErrNoTrustedKey) {
		t.Fatalf("a release build with no key must refuse: %v", err)
	}
	// A development build may, with a warning.
	f.DevBuild = true
	if k, err := f.TrustedKey(context.Background()); err != nil || k.N.Cmp(other.N) != 0 {
		t.Fatalf("dev build: %v", err)
	}
	if !strings.Contains(warned.String(), "development build") {
		t.Fatalf("%q", warned.String())
	}
	for v, dev := range map[string]bool{"dev": true, "0.0.0-dev": true, "1.2.0": false, "1.2.1-next": false, "abc123-dirty": false} {
		if IsDevVersion(v) != dev {
			t.Errorf("IsDevVersion(%q) = %v", v, !dev)
		}
	}
}

func TestCompareVersions(t *testing.T) {
	for _, c := range []struct {
		a, b  string
		order int
		ok    bool
	}{
		{"1.2.3", "1.2.3", 0, true},
		{"1.2.3", "1.10.0", -1, true},
		{"v2.0.0", "1.9.9", 1, true},
		{"1.2.3-rc.1", "1.2.3", -1, true},
		{"1.2.3-rc.2", "1.2.3-rc.10", -1, true},
		{"1.2.4-next", "1.2.3", 1, true},
		{"1.2.3+build.5", "1.2.3", 0, true},
		{"abc123-dirty", "1.0.0", 0, false},
	} {
		order, ok := Compare(c.a, c.b)
		if order != c.order || ok != c.ok {
			t.Errorf("Compare(%q, %q) = %d %v, want %d %v", c.a, c.b, order, ok, c.order, c.ok)
		}
	}
	if !Older("1.0.0", "1.1.0") || Older("1.1.0", "1.0.0") || Older("abc", "1.0.0") {
		t.Fatal("Older")
	}
}
