package cmd

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/zalando/go-keyring"
)

// Every test in this package uses an in-memory keychain, never the real one.
func init() { keyring.MockInit() }

// fakePathCreators is a stand-in for /api/creator on the PathCreators server.
type fakePathCreators struct {
	mu        sync.Mutex
	srv       *httptest.Server
	answers   []string // token endpoint answers, in order ("ok" hands out the next token)
	polls     int
	issued    []string
	revoked   []string
	foreign   bool // send a verification address on another site
	userAgent string
	device    string
}

func newFake(t *testing.T, answers ...string) *fakePathCreators {
	t.Helper()
	f := &fakePathCreators{answers: answers}
	mux := http.NewServeMux()
	mux.HandleFunc("POST /api/creator/device/code", func(w http.ResponseWriter, r *http.Request) {
		_ = r.ParseForm()
		f.mu.Lock()
		f.userAgent = r.UserAgent()
		f.device = r.PostForm.Get("client_name")
		f.mu.Unlock()
		base := f.srv.URL
		if f.foreign {
			base = "https://phish.example.org"
		}
		writeJSON(w, 200, map[string]any{
			"device_code": "dc-1", "user_code": "WDJB-MJHT",
			"verification_uri": base + "/device", "verification_uri_complete": base + "/device#code=WDJB-MJHT",
			"expires_in": 600, "interval": 5,
		})
	})
	mux.HandleFunc("POST /api/creator/device/token", func(w http.ResponseWriter, r *http.Request) {
		f.mu.Lock()
		defer f.mu.Unlock()
		answer := f.answers[min(f.polls, len(f.answers)-1)]
		f.polls++
		if answer != "ok" {
			writeJSON(w, 400, map[string]string{"error": answer})
			return
		}
		token := "pcb_" + strings.Repeat(string(rune('a'+len(f.issued))), 43)
		f.issued = append(f.issued, token)
		writeJSON(w, 200, map[string]any{
			"access_token": token, "token_type": "Bearer", "expires_in": 3600,
			"expires_at": "2027-01-02T23:30:00Z", "access_ends_at": "2027-01-01T23:30:00Z",
			"builder": map[string]string{"id": "u1", "display_name": "Daniel", "email": "daniel@example.org"},
			"team":    map[string]string{"id": "t1", "name": "Lamplight", "status": "approved"},
			"event":   map[string]string{"id": "e1", "name": "Build Night Beirut"},
		})
	})
	mux.HandleFunc("GET /api/creator/me", func(w http.ResponseWriter, r *http.Request) {
		if !f.live(r) {
			writeJSON(w, 401, map[string]any{"detail": map[string]string{"code": "not_signed_in"}})
			return
		}
		writeJSON(w, 200, map[string]any{
			"builder":    map[string]string{"display_name": "Daniel", "email": "daniel@example.org"},
			"team":       map[string]string{"name": "Lamplight", "status": "approved"},
			"event":      map[string]any{"name": "Build Night Beirut", "window_opens_at": "2027-01-01T18:00:00Z", "window_closes_at": "2027-01-01T22:30:00Z"},
			"expires_at": "2027-01-01T23:30:00Z", "ai_access": true,
		})
	})
	mux.HandleFunc("POST /api/creator/logout", func(w http.ResponseWriter, r *http.Request) {
		if !f.live(r) {
			writeJSON(w, 401, map[string]any{"detail": map[string]string{"code": "not_signed_in"}})
			return
		}
		f.mu.Lock()
		f.revoked = append(f.revoked, strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer "))
		f.mu.Unlock()
		w.WriteHeader(204)
	})
	f.srv = httptest.NewServer(mux)
	t.Cleanup(f.srv.Close)
	t.Setenv("PATHCREATORS_URL", f.srv.URL)
	return f
}

func (f *fakePathCreators) live(r *http.Request) bool {
	f.mu.Lock()
	defer f.mu.Unlock()
	token := strings.TrimPrefix(r.Header.Get("Authorization"), "Bearer ")
	for _, t := range f.revoked {
		if t == token {
			return false
		}
	}
	for _, t := range f.issued {
		if t == token {
			return true
		}
	}
	return false
}

func writeJSON(w http.ResponseWriter, status int, v any) {
	w.Header().Set("Content-Type", "application/json")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(v)
}

// quickSignIn makes the sign-in commands fast and offline-safe in tests.
func quickSignIn(t *testing.T) *[]string {
	t.Helper()
	opened := &[]string{}
	savedOpen, savedSleep, savedNow := openBrowser, signinSleep, nowFunc
	t.Cleanup(func() { openBrowser, signinSleep, nowFunc = savedOpen, savedSleep, savedNow })
	openBrowser = func(u string) error { *opened = append(*opened, u); return nil }
	signinSleep = func(ctx context.Context, _ time.Duration) error { return ctx.Err() }
	nowFunc = func() time.Time { return time.Date(2027, 1, 1, 19, 0, 0, 0, time.UTC) }
	t.Setenv("CREATOR_NO_BROWSER", "")
	t.Setenv("SSH_CONNECTION", "")
	t.Setenv("DISPLAY", ":0")
	t.Setenv("CREATOR_CREDENTIAL_STORE", "")
	return opened
}

// The demo, terminal side: login, whoami, token for Claude Code, logout.
func TestLoginWhoamiTokenLogout(t *testing.T) {
	opened := quickSignIn(t)
	f := newFake(t, "authorization_pending", "slow_down", "ok")
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", home)

	code, out, errOut := run2(t, "login")
	if code != 0 {
		t.Fatalf("login exit %d\nstdout:\n%s\nstderr:\n%s", code, out, errOut)
	}
	for _, want := range []string{f.srv.URL + "/device", "WDJB-MJHT", "Signed in as Daniel on team Lamplight (Build Night Beirut)", "saved in"} {
		if !strings.Contains(out, want) {
			t.Errorf("login output lacks %q:\n%s", want, out)
		}
	}
	if len(*opened) != 1 || (*opened)[0] != f.srv.URL+"/device#code=WDJB-MJHT" {
		t.Errorf("browser opened %v", *opened)
	}
	token := f.issued[0]
	if strings.Contains(out+errOut, token) {
		t.Fatal("login must never print the token")
	}
	if !strings.HasPrefix(f.userAgent, "creator/") || !strings.Contains(f.device, "Creator ") {
		t.Errorf("client identification: UA %q, client_name %q", f.userAgent, f.device)
	}
	if files, _ := filepath.Glob(filepath.Join(home, "*", "credentials.json")); len(files) != 0 {
		t.Errorf("with a keychain, no credentials file should be written: %v", files)
	}

	code, out, _ = run2(t, "whoami")
	if code != 0 || !strings.Contains(out, "Lamplight (approved)") || !strings.Contains(out, "Daniel <daniel@example.org>") {
		t.Fatalf("whoami exit %d:\n%s", code, out)
	}
	if strings.Contains(out, token) {
		t.Fatal("whoami must never print the token")
	}

	code, out, errOut = run2(t, "token")
	if code != 0 || out != token+"\n" || errOut != "" {
		t.Fatalf("token: exit %d, stdout %q, stderr %q", code, out, errOut)
	}

	code, out, _ = run2(t, "logout")
	if code != 0 || !strings.Contains(out, "Signed out") {
		t.Fatalf("logout exit %d: %s", code, out)
	}
	if len(f.revoked) != 1 || f.revoked[0] != token {
		t.Fatalf("server revoked %v", f.revoked)
	}
	code, out, errOut = run2(t, "token")
	if code != 1 || out != "" || !strings.Contains(errOut, "creator login") {
		t.Fatalf("token after logout: exit %d, stdout %q, stderr %q", code, out, errOut)
	}
	code, out, _ = run2(t, "logout")
	if code != 0 || !strings.Contains(out, "Nothing to do") {
		t.Fatalf("second logout: %d %s", code, out)
	}
}

// run2 is execute() without resetting HOME, so state survives between commands.
func run2(t *testing.T, args ...string) (int, string, string) {
	t.Helper()
	var out, errOut strings.Builder
	code := run(context.Background(), newRootCmd(), args, &out, &errOut)
	return code, out.String(), errOut.String()
}

func signedIn(t *testing.T, answers ...string) *fakePathCreators {
	t.Helper()
	quickSignIn(t)
	f := newFake(t, answers...)
	home := t.TempDir()
	t.Setenv("HOME", home)
	t.Setenv("XDG_CONFIG_HOME", home)
	if code, out, errOut := run2(t, "login", "--no-browser"); code != 0 {
		t.Fatalf("login: %d\n%s\n%s", code, out, errOut)
	}
	return f
}

func TestTokenExplainsAnEndedSignIn(t *testing.T) {
	signedIn(t, "ok")
	nowFunc = func() time.Time { return time.Date(2027, 1, 3, 0, 0, 0, 0, time.UTC) } // past the hard cap
	code, out, errOut := run2(t, "token")
	if code != 1 || out != "" || !strings.Contains(errOut, "sign-in ended") || !strings.Contains(errOut, "creator login") {
		t.Fatalf("exit %d, stdout %q, stderr %q", code, out, errOut)
	}
}

func TestWhoamiWhenTheServerNoLongerAcceptsTheToken(t *testing.T) {
	f := signedIn(t, "ok")
	f.revoked = append(f.revoked, f.issued[0])
	code, _, errOut := run2(t, "whoami")
	if code != 1 || !strings.Contains(errOut, "isn't valid any more") {
		t.Fatalf("exit %d: %s", code, errOut)
	}
}

func TestLoginAgainRevokesTheOldSignIn(t *testing.T) {
	f := signedIn(t, "ok")
	f.polls = 0
	if code, _, errOut := run2(t, "login", "--no-browser"); code != 0 {
		t.Fatalf("second login: %s", errOut)
	}
	if len(f.issued) != 2 || len(f.revoked) != 1 || f.revoked[0] != f.issued[0] {
		t.Fatalf("issued %v, revoked %v", f.issued, f.revoked)
	}
	if _, out, _ := run2(t, "token"); out != f.issued[1]+"\n" {
		t.Fatalf("token should be the new one, got %q", out)
	}
}

func TestLoginDeniedOrExpired(t *testing.T) {
	for answer, want := range map[string]string{"access_denied": "not approved", "expired_token": "expired"} {
		t.Run(answer, func(t *testing.T) {
			quickSignIn(t)
			newFake(t, "authorization_pending", answer)
			t.Setenv("XDG_CONFIG_HOME", t.TempDir())
			code, _, errOut := run2(t, "login")
			if code != 1 || !strings.Contains(errOut, want) {
				t.Fatalf("exit %d: %s", code, errOut)
			}
			if code, _, _ := run2(t, "token"); code != 1 {
				t.Fatal("nothing should be saved")
			}
		})
	}
}

func TestLoginRefusesAddressesOnAnotherSite(t *testing.T) {
	opened := quickSignIn(t)
	f := newFake(t, "ok")
	f.foreign = true
	t.Setenv("XDG_CONFIG_HOME", t.TempDir())
	code, _, errOut := run2(t, "login")
	if code != 1 || !strings.Contains(errOut, "not on its own site") {
		t.Fatalf("exit %d: %s", code, errOut)
	}
	if len(*opened) != 0 || f.polls != 0 {
		t.Fatal("nothing should be opened or polled")
	}
}

func TestNoBrowserWithoutADisplay(t *testing.T) {
	if runtime.GOOS != "linux" {
		t.Skip("display detection is Linux-only")
	}
	opened := quickSignIn(t)
	newFake(t, "ok")
	t.Setenv("XDG_CONFIG_HOME", t.TempDir())
	t.Setenv("DISPLAY", "")
	t.Setenv("WAYLAND_DISPLAY", "")
	if code, _, errOut := run2(t, "login"); code != 0 {
		t.Fatal(errOut)
	}
	if len(*opened) != 0 {
		t.Fatalf("no browser should be started without a display: %v", *opened)
	}
}

func TestFileFallbackWithoutAKeychain(t *testing.T) {
	keyring.MockInitWithError(errors.New("no secret service"))
	t.Cleanup(keyring.MockInit)
	quickSignIn(t)
	f := newFake(t, "ok")
	home := t.TempDir()
	t.Setenv("XDG_CONFIG_HOME", home)
	code, out, errOut := run2(t, "login", "--no-browser")
	if code != 0 || !strings.Contains(out, "only you can read") {
		t.Fatalf("exit %d\n%s\n%s", code, out, errOut)
	}
	path := filepath.Join(home, "pathcreators", "credentials.json")
	if runtime.GOOS == "darwin" || runtime.GOOS == "windows" {
		t.Skip("the folder name differs; covered on Linux")
	}
	info, err := os.Stat(path)
	if err != nil {
		t.Fatal(err)
	}
	if info.Mode().Perm() != 0o600 {
		t.Fatalf("mode %v", info.Mode().Perm())
	}
	if _, out, _ := run2(t, "token"); out != f.issued[0]+"\n" {
		t.Fatalf("token from the file: %q", out)
	}
	if _, out, _ := run2(t, "whoami"); !strings.Contains(out, "credentials.json") {
		t.Fatalf("whoami should say where it is saved:\n%s", out)
	}
}

func TestConfigServer(t *testing.T) {
	t.Setenv("PATHCREATORS_URL", "")
	t.Setenv("XDG_CONFIG_HOME", t.TempDir())
	if code, _, errOut := run2(t, "config", "server", "http://evil.example.org"); code != 1 || !strings.Contains(errOut, "https://") {
		t.Fatalf("plain http elsewhere must be refused: %d %s", code, errOut)
	}
	if code, out, _ := run2(t, "config", "server", "https://pathcreators.example.org/"); code != 0 || !strings.Contains(out, "https://pathcreators.example.org.") {
		t.Fatalf("set: %d %s", code, out)
	}
	if _, out, _ := run2(t, "config", "server"); out != "https://pathcreators.example.org\n" {
		t.Fatalf("get: %q", out)
	}
}

func TestPlainDropsControlCharacters(t *testing.T) {
	if got := plain("Team \x1b[31mRed\x1b[0m\n"); got != "Team [31mRed[0m" {
		t.Fatalf("plain = %q", got)
	}
}
