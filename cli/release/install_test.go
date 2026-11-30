package release

import (
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"testing"
)

const version = "1.2.3"

func platformName(t *testing.T) string {
	t.Helper()
	if runtime.GOOS != "linux" && runtime.GOOS != "darwin" {
		t.Skip("install.sh is for macOS and Linux")
	}
	return fmt.Sprintf("creator_%s_%s", runtime.GOOS, runtime.GOARCH)
}

// shFixture serves a signed release and a rendered install.sh, like /api/creator does.
type shFixture struct {
	*releaseDir
	server *httptest.Server
	mu     sync.Mutex
	script func() string // what /api/creator/install.sh serves
}

func (f *shFixture) setScript(script func() string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.script = script
}

func (f *shFixture) rendered() string {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.script()
}

func newShFixture(t *testing.T) *shFixture {
	t.Helper()
	if _, err := exec.LookPath("openssl"); err != nil {
		t.Skip("openssl is not installed")
	}
	f := &shFixture{
		releaseDir: newRelease(t, map[string][]byte{
			platformName(t):             []byte(fakeCreator),
			"creator_windows_amd64.exe": []byte("MZ not for this computer"),
		}, version),
	}
	good, _ := keys(t)
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/creator/download/{name}", func(w http.ResponseWriter, r *http.Request) {
		http.ServeFile(w, r, filepath.Join(f.dir, filepath.Base(r.PathValue("name"))))
	})
	mux.HandleFunc("GET /api/creator/install.sh", func(w http.ResponseWriter, r *http.Request) {
		_, _ = w.Write([]byte(f.rendered()))
	})
	f.server = httptest.NewUnstartedServer(mux)
	url := "http://" + f.server.Listener.Addr().String()
	f.setScript(func() string { return render(t, "install.sh", url, version, good) })
	f.server.Start()
	t.Cleanup(f.server.Close)
	return f
}

type result struct {
	code      int
	stdout    string
	stderr    string
	installed string
	log       string
}

// install runs the one-liner, curl -fsSL <url>/api/creator/install.sh | <shell>.
func (f *shFixture) install(shell string, env ...string) result {
	f.t.Helper()
	if _, err := exec.LookPath("curl"); err != nil {
		f.t.Skip("curl is not installed")
	}
	home := f.t.TempDir()
	bin := filepath.Join(home, "bin")
	logFile := filepath.Join(home, "creator.log")
	cmd := exec.Command("sh", "-c", fmt.Sprintf("curl -fsSL %s/api/creator/install.sh | %s", f.server.URL, shell))
	cmd.Env = append([]string{
		"HOME=" + home, "PATH=" + os.Getenv("PATH"), "TMPDIR=" + home,
		"CREATOR_INSTALL_DIR=" + bin, "CREATOR_FAKE_LOG=" + logFile, "PATHCREATORS_NO_LOGIN=1",
	}, env...)
	var out, errOut strings.Builder
	cmd.Stdout, cmd.Stderr = &out, &errOut
	err := cmd.Run()
	r := result{stdout: out.String(), stderr: errOut.String()}
	if ee, ok := err.(*exec.ExitError); ok {
		r.code = ee.ExitCode()
	} else if err != nil {
		f.t.Fatal(err)
	}
	if data, err := os.ReadFile(filepath.Join(bin, "creator")); err == nil {
		r.installed = string(data)
	}
	if data, err := os.ReadFile(logFile); err == nil {
		r.log = string(data)
	}
	return r
}

func shells(t *testing.T) []string {
	var found []string
	for _, s := range []string{"sh", "dash", "bash --posix", "busybox sh"} {
		if _, err := exec.LookPath(strings.Fields(s)[0]); err == nil {
			found = append(found, s)
		}
	}
	if len(found) == 0 {
		t.Skip("no POSIX shell")
	}
	return found
}

func TestOneLinerInstallsAndVerifies(t *testing.T) {
	f := newShFixture(t)
	for _, shell := range shells(t) {
		t.Run(shell, func(t *testing.T) {
			r := f.install(shell)
			if r.code != 0 {
				t.Fatalf("exit %d\nstdout:\n%s\nstderr:\n%s", r.code, r.stdout, r.stderr)
			}
			if r.installed != fakeCreator {
				t.Fatal("the installed file is not the release binary")
			}
			if r.log != "config server "+f.server.URL+"\n" {
				t.Fatalf("installer ran creator with %q", r.log)
			}
			for _, want := range []string{"This will:", "Creator " + version, "signed by PathCreators", "matches its SHA-256 checksum", "creator login"} {
				if !strings.Contains(r.stdout, want) {
					t.Errorf("output lacks %q:\n%s", want, r.stdout)
				}
			}
		})
	}
}

func expectRefused(t *testing.T, r result, why string) {
	t.Helper()
	if r.code == 0 {
		t.Fatalf("the installer accepted it:\n%s", r.stdout)
	}
	if !strings.Contains(r.stderr, why) {
		t.Fatalf("stderr should say %q:\n%s", why, r.stderr)
	}
	if r.installed != "" || r.log != "" {
		t.Fatal("nothing may be installed or run after a failed check")
	}
}

func TestTamperedBinaryIsRefused(t *testing.T) {
	f := newShFixture(t)
	f.write(platformName(t), []byte("#!/bin/sh\necho evil\n")) // SHA256SUMS still lists the real one
	expectRefused(t, f.install("sh"), "does not match its checksum")
}

func TestSwappedChecksumsAreRefused(t *testing.T) {
	// Whoever controls the download folder swaps the binary and rewrites SHA256SUMS, but can't
	// sign it with PathCreators' key: the old signature no longer matches.
	f := newShFixture(t)
	f.write(platformName(t), []byte("#!/bin/sh\necho evil\n"))
	f.write("SHA256SUMS", f.sums(version))
	expectRefused(t, f.install("sh"), "not signed by PathCreators")
}

func TestSignatureFromAnotherKeyIsRefused(t *testing.T) {
	f := newShFixture(t)
	_, stranger := keys(t)
	f.write(platformName(t), []byte("#!/bin/sh\necho evil\n"))
	f.sign(f.sums(version), stranger)
	expectRefused(t, f.install("sh"), "not signed by PathCreators")
}

func TestReplayedOldReleaseIsRefused(t *testing.T) {
	// A genuine, correctly signed older release put back in the folder.
	f := newShFixture(t)
	good, _ := keys(t)
	f.sign(f.sums("1.2.2"), good)
	expectRefused(t, f.install("sh"), "instead of "+version)
}

func TestMissingKeyOrPlatformIsRefused(t *testing.T) {
	f := newShFixture(t)
	f.setScript(func() string { return render(t, "install.sh", f.server.URL, version, nil) })
	expectRefused(t, f.install("sh"), "has no signing key")

	g := newShFixture(t)
	if err := os.Remove(filepath.Join(g.dir, platformName(t))); err != nil {
		t.Fatal(err)
	}
	good, _ := keys(t)
	g.sign(g.sums(version), good)
	expectRefused(t, g.install("sh"), "no Creator download for")
}

func TestPlainHTTPIsOnlyAllowedForThisComputer(t *testing.T) {
	f := newShFixture(t)
	good, _ := keys(t)
	f.setScript(func() string { return render(t, "install.sh", "http://pathcreators.example.org", version, good) })
	expectRefused(t, f.install("sh"), "insecure connection")
}

// R-03: the installer saves the server that made it; PATHCREATORS_URL can't redirect it.
func TestPathcreatorsURLIsIgnored(t *testing.T) {
	f := newShFixture(t)
	r := f.install("sh", "PATHCREATORS_URL=https://evil.example")
	if r.code != 0 || r.log != "config server "+f.server.URL+"\n" {
		t.Fatalf("exit %d, creator calls %q\n%s%s", r.code, r.log, r.stdout, r.stderr)
	}
	if strings.Contains(r.stdout+r.stderr, "evil.example") {
		t.Fatal("the installer used PATHCREATORS_URL")
	}
}

func TestWithoutOpenSSLItStops(t *testing.T) {
	f := newShFixture(t)
	// A PATH with the tools the script needs, except openssl.
	bin := t.TempDir()
	for _, tool := range []string{"sh", "uname", "mktemp", "rm", "cat", "grep", "printf", "sed", "tr", "awk"} {
		if path, err := exec.LookPath(tool); err == nil {
			_ = os.Symlink(path, filepath.Join(bin, tool))
		}
	}
	script := filepath.Join(t.TempDir(), "install.sh")
	if err := os.WriteFile(script, []byte(f.rendered()), 0o644); err != nil {
		t.Fatal(err)
	}
	cmd := exec.Command(filepath.Join(bin, "sh"), script)
	cmd.Env = []string{"PATH=" + bin, "HOME=" + t.TempDir()}
	out, err := cmd.CombinedOutput()
	if err == nil || !strings.Contains(string(out), "has no openssl") {
		t.Fatalf("err %v, output:\n%s", err, out)
	}
}
