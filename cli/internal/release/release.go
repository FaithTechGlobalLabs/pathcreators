// Package release checks files from PathCreators' signed channels before Creator uses them:
// the Creator release ("creator update", E06.S1 layout) and the FaithTech plugin channel
// (E06.S6). Both are folders with
//
//   - SHA256SUMS: "version <v>", then "<sha256>  <file name>" lines;
//   - SHA256SUMS.sig: RSA PKCS#1 v1.5 / SHA-256 signature of SHA256SUMS
//     (openssl dgst -sha256 -sign), by the Creator release key.
//
// The key Creator trusts is the one built into the binary (SigningKey, set with -ldflags by
// every release build: cli/.goreleaser.yaml, cli/release/build-local.sh, cli/justfile). A
// binary without one refuses to install anything (fail closed), with two exceptions for
// development, each announced with a warning: a development build (version "dev" or
// "…-dev"), or a server on this computer (127.0.0.1, localhost). Only then is the key the
// server publishes (/api/creator/signing-key.pem) used. The files themselves come from the
// download folder, which can never swap the key.
package release

import (
	"bufio"
	"bytes"
	"context"
	"crypto"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"encoding/pem"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"regexp"
	"strings"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/version"
)

// SigningKey is the release public key built into this binary: base64 DER (as
// PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY), or PEM. Release builds set it with
// -ldflags "-X github.com/estephanbe/pathcreators/cli/internal/release.SigningKey=<base64>".
var SigningKey = ""

// MinKeyBits is the smallest RSA key accepted (the server refuses smaller ones too).
const MinKeyBits = 3072

const (
	// SumsName and SignatureName are the checksum file and its signature.
	SumsName      = "SHA256SUMS"
	SignatureName = "SHA256SUMS.sig"
	maxSums       = 1 << 20
)

var (
	sumLine     = regexp.MustCompile(`^([0-9a-f]{64}) [ *]([A-Za-z0-9][A-Za-z0-9._-]{0,127})$`)
	versionLine = regexp.MustCompile(`^version ([0-9A-Za-z][0-9A-Za-z.+_-]{0,63})$`)
	// ErrBadSignature means SHA256SUMS wasn't signed by the trusted key.
	ErrBadSignature = errors.New("the download's signature doesn't match PathCreators' release key")
	// ErrChecksum means a file isn't the one SHA256SUMS lists.
	ErrChecksum = errors.New("the downloaded file doesn't match its signed checksum")
)

// Sums is a verified SHA256SUMS.
type Sums struct {
	Version string
	Files   map[string]string // file name -> lower-case hex SHA-256
}

// ParseKey reads a PEM or base64-DER RSA public key of at least MinKeyBits.
func ParseKey(text string) (*rsa.PublicKey, error) {
	text = strings.TrimSpace(text)
	var der []byte
	if block, _ := pem.Decode([]byte(text)); block != nil {
		der = block.Bytes
	} else {
		b, err := base64.StdEncoding.DecodeString(text)
		if err != nil {
			return nil, errors.New("the release key is neither PEM nor base64")
		}
		der = b
	}
	pub, err := x509.ParsePKIXPublicKey(der)
	if err != nil {
		return nil, fmt.Errorf("the release key can't be read: %w", err)
	}
	key, ok := pub.(*rsa.PublicKey)
	if !ok || key.N.BitLen() < MinKeyBits {
		return nil, fmt.Errorf("the release key must be RSA with at least %d bits", MinKeyBits)
	}
	return key, nil
}

// Verify checks sig over sums with key and parses sums.
func Verify(key *rsa.PublicKey, sums, sig []byte) (Sums, error) {
	digest := sha256.Sum256(sums)
	if err := rsa.VerifyPKCS1v15(key, crypto.SHA256, digest[:], sig); err != nil {
		return Sums{}, ErrBadSignature
	}
	return ParseSums(sums)
}

// ParseSums reads SHA256SUMS (call it only on signed content; Verify does).
func ParseSums(data []byte) (Sums, error) {
	s := Sums{Files: map[string]string{}}
	sc := bufio.NewScanner(bytes.NewReader(data))
	first := true
	for sc.Scan() {
		line := strings.TrimSpace(sc.Text())
		if line == "" {
			continue
		}
		if first {
			m := versionLine.FindStringSubmatch(line)
			if m == nil {
				return Sums{}, errors.New(`SHA256SUMS must start with a "version" line`)
			}
			s.Version, first = m[1], false
			continue
		}
		m := sumLine.FindStringSubmatch(line)
		if m == nil {
			return Sums{}, errors.New("SHA256SUMS has a line Creator can't read")
		}
		s.Files[m[2]] = m[1]
	}
	if first {
		return Sums{}, errors.New("SHA256SUMS is empty")
	}
	return s, sc.Err()
}

// Check reports whether data is the file name as SHA256SUMS lists it.
func (s Sums) Check(name string, data []byte) error {
	want, ok := s.Files[name]
	if !ok {
		return fmt.Errorf("%s isn't part of the signed release", name)
	}
	got := sha256.Sum256(data)
	if hex.EncodeToString(got[:]) != want {
		return ErrChecksum
	}
	return nil
}

// Fetcher downloads from one PathCreators server.
type Fetcher struct {
	Server    string // normalised, no trailing slash
	HTTP      *http.Client
	UserAgent string
	// DevBuild: this binary is a development build, which may use the server's key.
	DevBuild bool
	// Warn receives the warning printed when a development exception applies (nil: stderr).
	Warn io.Writer
}

// ErrNoTrustedKey means this binary has no built-in release key and no development exception
// applies, so nothing it downloads can be trusted.
var ErrNoTrustedKey = errors.New("this Creator has no built-in release key, so it can't check downloads. Install Creator again from your team page, then try again")

// IsDevVersion reports whether v is a development build's version ("dev", "0.0.0-dev").
func IsDevVersion(v string) bool { return v == "dev" || strings.HasSuffix(v, "-dev") }

func isLoopbackServer(server string) bool {
	u, err := url.Parse(server)
	if err != nil {
		return false
	}
	host := u.Hostname()
	if host == "localhost" {
		return true
	}
	ip := net.ParseIP(host)
	return ip != nil && ip.IsLoopback()
}

// NewFetcher returns a Fetcher with a bounded client that never follows a redirect off the
// server (a signed file is safe from anywhere, but the key is not).
func NewFetcher(server, userAgent string) *Fetcher {
	return &Fetcher{Server: server, UserAgent: userAgent, DevBuild: IsDevVersion(version.Version), HTTP: &http.Client{
		Timeout: 2 * time.Minute,
		CheckRedirect: func(req *http.Request, via []*http.Request) error {
			return http.ErrUseLastResponse
		},
	}}
}

// Get downloads server+path, at most limit bytes.
func (f *Fetcher) Get(ctx context.Context, path string, limit int64) ([]byte, error) {
	url := path
	if strings.HasPrefix(path, "/") {
		url = f.Server + path
	} else if !strings.HasPrefix(path, f.Server+"/") {
		return nil, fmt.Errorf("refusing to download %s: it isn't on %s", path, f.Server)
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	if f.UserAgent != "" {
		req.Header.Set("User-Agent", f.UserAgent)
	}
	resp, err := f.HTTP.Do(req)
	if err != nil {
		return nil, fmt.Errorf("couldn't reach PathCreators at %s", f.Server)
	}
	defer resp.Body.Close()
	if resp.StatusCode == http.StatusNotFound {
		return nil, ErrNotFound
	}
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("PathCreators answered %s for %s", resp.Status, url)
	}
	data, err := io.ReadAll(io.LimitReader(resp.Body, limit+1))
	if err != nil {
		return nil, err
	}
	if int64(len(data)) > limit {
		return nil, fmt.Errorf("%s is larger than expected", url)
	}
	return data, nil
}

// ErrNotFound means the server doesn't offer the file.
var ErrNotFound = errors.New("not offered by this PathCreators server")

// TrustedKey is the built-in key. Without one it fails closed (ErrNoTrustedKey), unless this is
// a development build or the server is on this computer: then it warns and uses the key the
// server publishes.
func (f *Fetcher) TrustedKey(ctx context.Context) (*rsa.PublicKey, error) {
	if strings.TrimSpace(SigningKey) != "" {
		return ParseKey(SigningKey)
	}
	var why string
	switch {
	case f.DevBuild:
		why = "this is a development build of Creator"
	case isLoopbackServer(f.Server):
		why = "the PathCreators server is on this computer"
	default:
		return nil, ErrNoTrustedKey
	}
	w := f.Warn
	if w == nil {
		w = os.Stderr
	}
	fmt.Fprintf(w, "! Warning: Creator has no built-in release key; trusting the key %s publishes, because %s. Release builds never do this.\n", f.Server, why)
	data, err := f.Get(ctx, "/api/creator/signing-key.pem", 64<<10)
	if errors.Is(err, ErrNotFound) {
		return nil, errors.New("this PathCreators server has no release key set up yet; ask an organiser")
	}
	if err != nil {
		return nil, err
	}
	return ParseKey(string(data))
}

// SignedSums downloads and verifies base+"/SHA256SUMS" and its signature.
func (f *Fetcher) SignedSums(ctx context.Context, key *rsa.PublicKey, base string) (Sums, error) {
	sums, err := f.Get(ctx, base+"/"+SumsName, maxSums)
	if err != nil {
		return Sums{}, err
	}
	sig, err := f.Get(ctx, base+"/"+SignatureName, 4096)
	if err != nil {
		return Sums{}, err
	}
	return Verify(key, sums, sig)
}
