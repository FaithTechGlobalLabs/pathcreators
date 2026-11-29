package release

import (
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"encoding/pem"
	"fmt"
	"math/big"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"
	"testing"
)

// Release keys are generated at run time (never committed): one "PathCreators" key and one
// stranger's, shared by the tests in this package.
var (
	keysOnce     sync.Once
	releaseKey   *rsa.PrivateKey
	strangersKey *rsa.PrivateKey
)

func keys(t *testing.T) (*rsa.PrivateKey, *rsa.PrivateKey) {
	t.Helper()
	keysOnce.Do(func() {
		var err error
		if releaseKey, err = rsa.GenerateKey(rand.Reader, 3072); err != nil {
			panic(err)
		}
		if strangersKey, err = rsa.GenerateKey(rand.Reader, 3072); err != nil {
			panic(err)
		}
	})
	return releaseKey, strangersKey
}

func publicPEM(t *testing.T, key *rsa.PublicKey) string {
	t.Helper()
	der, err := x509.MarshalPKIXPublicKey(key)
	if err != nil {
		t.Fatal(err)
	}
	return strings.TrimSpace(string(pem.EncodeToMemory(&pem.Block{Type: "PUBLIC KEY", Bytes: der})))
}

// releaseDir is a signed release laid out like the PathCreators download folder.
type releaseDir struct {
	t   *testing.T
	dir string
}

func newRelease(t *testing.T, files map[string][]byte, version string) *releaseDir {
	t.Helper()
	r := &releaseDir{t: t, dir: t.TempDir()}
	for name, data := range files {
		r.write(name, data)
	}
	good, _ := keys(t)
	r.sign(r.sums(version), good)
	return r
}

func (r *releaseDir) write(name string, data []byte) {
	r.t.Helper()
	if err := os.WriteFile(filepath.Join(r.dir, name), data, 0o644); err != nil {
		r.t.Fatal(err)
	}
}

// sums is SHA256SUMS for every creator_* file: a signed version line, then sha256sum lines.
func (r *releaseDir) sums(version string) []byte {
	entries, _ := os.ReadDir(r.dir)
	var names []string
	for _, e := range entries {
		if strings.HasPrefix(e.Name(), "creator_") {
			names = append(names, e.Name())
		}
	}
	sort.Strings(names)
	var b strings.Builder
	fmt.Fprintf(&b, "version %s\n", version)
	for _, n := range names {
		data, _ := os.ReadFile(filepath.Join(r.dir, n))
		sum := sha256.Sum256(data)
		fmt.Fprintf(&b, "%s  %s\n", hex.EncodeToString(sum[:]), n)
	}
	return []byte(b.String())
}

// sign writes SHA256SUMS and its RSA PKCS#1 v1.5 / SHA-256 signature, as
// `openssl dgst -sha256 -sign` makes it.
func (r *releaseDir) sign(sums []byte, key *rsa.PrivateKey) {
	r.t.Helper()
	digest := sha256.Sum256(sums)
	sig, err := rsa.SignPKCS1v15(rand.Reader, key, crypto.SHA256, digest[:])
	if err != nil {
		r.t.Fatal(err)
	}
	r.write("SHA256SUMS", sums)
	r.write("SHA256SUMS.sig", sig)
}

// render fills in a script the way the backend does (security/device/downloads.py).
func render(t *testing.T, script, base, version string, key *rsa.PrivateKey) string {
	t.Helper()
	if key == nil {
		return renderPublic(t, script, base, version, nil)
	}
	return renderPublic(t, script, base, version, &key.PublicKey)
}

func renderPublic(t *testing.T, script, base, version string, key *rsa.PublicKey) string {
	t.Helper()
	data, err := os.ReadFile(script)
	if err != nil {
		t.Fatal(err)
	}
	s := strings.ReplaceAll(string(data), "@@PATHCREATORS_URL@@", base)
	s = strings.ReplaceAll(s, "@@CREATOR_VERSION@@", version)
	if key != nil {
		s = strings.ReplaceAll(s, "@@SIGNING_KEY_PEM@@", publicPEM(t, key))
		s = strings.ReplaceAll(s, "@@SIGNING_KEY_MODULUS@@", base64.StdEncoding.EncodeToString(key.N.FillBytes(make([]byte, key.Size()))))
		s = strings.ReplaceAll(s, "@@SIGNING_KEY_EXPONENT@@", base64.StdEncoding.EncodeToString(big.NewInt(int64(key.E)).Bytes()))
	}
	return s
}

// fakeCreator stands in for the real binary: it records how the installer ran it.
const fakeCreator = "#!/bin/sh\necho \"$@\" >> \"$CREATOR_FAKE_LOG\"\n"
