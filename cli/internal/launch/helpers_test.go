package launch

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"encoding/base64"
	"encoding/hex"
	"fmt"
	"net/http"
	"net/http/httptest"
	"sync"
	"testing"
	"time"
)

var (
	keyOnce sync.Once
	testKey *rsa.PrivateKey
)

func signingKey(t *testing.T) *rsa.PrivateKey {
	t.Helper()
	keyOnce.Do(func() {
		k, err := rsa.GenerateKey(rand.Reader, 3072)
		if err != nil {
			panic(err)
		}
		testKey = k
	})
	return testKey
}

type entry struct {
	name, body string
	kind       byte
}

func bundle(t *testing.T, version string, extra ...entry) []byte {
	t.Helper()
	files := []entry{
		{name: "./.claude-plugin/plugin.json", body: fmt.Sprintf(`{"name":"faithtech","version":%q}`, version)},
		{name: "./skills/pathcreators-guide/SKILL.md", body: "guide"},
		{name: "./skills/team-status/SKILL.md", body: "status"},
		{name: "./skills/help-me/SKILL.md", body: "help"},
	}
	files = append(files, extra...)
	var buf bytes.Buffer
	gz := gzip.NewWriter(&buf)
	tw := tar.NewWriter(gz)
	for _, f := range files {
		kind := f.kind
		if kind == 0 {
			kind = tar.TypeReg
		}
		h := &tar.Header{Name: f.name, Mode: 0o644, Size: int64(len(f.body)), Typeflag: kind, Linkname: "/etc/passwd"}
		if kind != tar.TypeReg {
			h.Size = 0
		}
		if err := tw.WriteHeader(h); err != nil {
			t.Fatal(err)
		}
		if kind == tar.TypeReg {
			_, _ = tw.Write([]byte(f.body))
		}
	}
	tw.Close()
	gz.Close()
	return buf.Bytes()
}

// channel is a fake PathCreators server serving a signed plugin channel and its key.
type channel struct {
	srv     *httptest.Server
	files   map[string][]byte
	version string
	sig     []byte // override the signature (tampering tests)
	mu      sync.Mutex
	hits    map[string]int
}

func newChannel(t *testing.T, version string, bundles map[string][]byte) *channel {
	t.Helper()
	key := signingKey(t)
	c := &channel{files: map[string][]byte{}, version: version, hits: map[string]int{}}
	sums := fmt.Sprintf("version %s\n", version)
	for v, data := range bundles {
		name := "faithtech-plugin_" + v + ".tar.gz"
		c.files[name] = data
		d := sha256.Sum256(data)
		sums += fmt.Sprintf("%s  %s\n", hex.EncodeToString(d[:]), name)
	}
	c.files["SHA256SUMS"] = []byte(sums)
	d := sha256.Sum256([]byte(sums))
	sig, _ := rsa.SignPKCS1v15(rand.Reader, key, crypto.SHA256, d[:])
	c.files["SHA256SUMS.sig"] = sig
	der, _ := x509.MarshalPKIXPublicKey(&key.PublicKey)
	c.srv = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		c.mu.Lock()
		c.hits[r.URL.Path]++
		c.mu.Unlock()
		if r.URL.Path == "/api/creator/signing-key.pem" {
			fmt.Fprint(w, base64.StdEncoding.EncodeToString(der))
			return
		}
		const prefix = PluginChannel + "/"
		if len(r.URL.Path) > len(prefix) && r.URL.Path[:len(prefix)] == prefix {
			name := r.URL.Path[len(prefix):]
			if name == "SHA256SUMS.sig" && c.sig != nil {
				_, _ = w.Write(c.sig)
				return
			}
			if data, ok := c.files[name]; ok {
				_, _ = w.Write(data)
				return
			}
		}
		http.NotFound(w, r)
	}))
	t.Cleanup(c.srv.Close)
	return c
}

func (c *channel) ref(version string) PluginRef {
	name := "faithtech-plugin_" + version + ".tar.gz"
	d := sha256.Sum256(c.files[name])
	return PluginRef{Version: version, File: name, SHA256: hex.EncodeToString(d[:])}
}

// status is a team status like the server's, with the window closing in left.
func status(left time.Duration, now time.Time) *Status {
	s := &Status{BuilderName: "Maya Haddad", AIAccess: true, TeamPageURL: "https://pc.example/teams/t1", ServerTime: now, MaxAge: 60}
	s.Team.ID, s.Team.Name = "t1", "Lamplight"
	s.Event.Name = "Build Night Beirut"
	s.Event.WindowOpensAt = now.Add(-time.Hour)
	s.Event.WindowClosesAt = now.Add(left)
	s.AI.Status, s.AI.PercentUsed, s.AI.Message = "ok", 34, "Your team has used 34% of its AI budget."
	s.SkillLevel = "never_built"
	return s
}
