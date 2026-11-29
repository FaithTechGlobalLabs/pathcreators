// Package launch is what "creator" does with no arguments (E06.S6, CRT-01 … CRT-03, CRT-09):
// show the FaithTech banner, run the pre-flight, and start the official Claude Code in the
// team repository with FaithTech's session settings. It never changes Claude Code itself:
// everything goes through supported extension points (--plugin-dir, --settings), and the
// builder's own Claude Code sign-in options are left alone (ADR-009).
//
// The team's status (GET /api/creator/session) is cached on this computer and asked for at
// most once a minute (Cache), whoever asks: the banner, the status line, the session hooks
// or /team-status. Time left is worked out locally from the window's close time, so the
// status line counts down between requests.
package launch

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"time"
)

// SessionPath is the session endpoint on the PathCreators server.
const SessionPath = "/api/creator/session"

// MinMaxAge is the shortest time Creator keeps an answer: one request a minute (CRT-03).
const MinMaxAge = 60 * time.Second

// MaxMaxAge caps the server's max_age_seconds, so a wrong answer can't freeze the status.
const MaxMaxAge = 10 * time.Minute

// TokenIdentity names a sign-in in the cache without keeping the token: a SHA-256 prefix.
func TokenIdentity(token string) string {
	sum := sha256.Sum256([]byte(token))
	return hex.EncodeToString(sum[:8])
}

// Status is the answer of GET /api/creator/session.
type Status struct {
	BuilderName string `json:"builder_name"`
	Team        struct {
		ID     string `json:"id"`
		Name   string `json:"name"`
		Status string `json:"status"`
	} `json:"team"`
	Event struct {
		ID             string    `json:"id"`
		Name           string    `json:"name"`
		Timezone       string    `json:"timezone"`
		WindowOpensAt  time.Time `json:"window_opens_at"`
		WindowClosesAt time.Time `json:"window_closes_at"`
	} `json:"event"`
	AIAccess bool `json:"ai_access"`
	AI       struct {
		Status            string `json:"status"`
		PercentUsed       int    `json:"percent_used"`
		BudgetPercentUsed int    `json:"budget_percent_used"`
		Message           string `json:"message"`
	} `json:"ai"`
	SkillLevel     string `json:"skill_level"`
	ProjectSummary string `json:"project_summary"`
	Repository     *struct {
		Name     string `json:"name"`
		FullName string `json:"full_name"`
		URL      string `json:"url"`
	} `json:"repository"`
	Deploy struct {
		State   string `json:"state"`
		AppURL  string `json:"app_url"`
		LiveSHA string `json:"live_sha"` // what the address serves; "" when nothing went live yet
	} `json:"deploy"`
	TeamPageURL string        `json:"team_page_url"`
	Plugin      *PluginRef    `json:"plugin"`
	ServerTime  time.Time     `json:"server_time"`
	MaxAge      int           `json:"max_age_seconds"`
	clockSkew   time.Duration // server time minus local time when fetched
}

// PluginRef is the FaithTech plugin version pinned for the event, and where to get it.
type PluginRef struct {
	Version      string `json:"version"`
	EventPinned  bool   `json:"event_pinned"` // the event pins it: install even if older
	File         string `json:"file"`
	SHA256       string `json:"sha256"`
	URL          string `json:"url"`
	ChecksumsURL string `json:"checksums_url"`
	SignatureURL string `json:"signature_url"`
}

// Window states.
const (
	WindowNotOpen = "not_open"
	WindowOpen    = "open"
	WindowClosed  = "closed"
)

// Window is the event window as it stands at now (local clock, corrected by the skew seen when
// the status was fetched): its state, time left until it closes, and until it opens.
func (s *Status) Window(now time.Time) (state string, left, opensIn time.Duration) {
	server := now.Add(s.clockSkew)
	switch {
	case server.Before(s.Event.WindowOpensAt):
		return WindowNotOpen, s.Event.WindowClosesAt.Sub(server), s.Event.WindowOpensAt.Sub(server)
	case !server.Before(s.Event.WindowClosesAt):
		return WindowClosed, 0, 0
	default:
		return WindowOpen, s.Event.WindowClosesAt.Sub(server), 0
	}
}

// Experienced reports whether the intake says the builder is experienced (CRT-05).
func (s *Status) Experienced() bool { return s.SkillLevel == "experienced" }

// Error kinds a fetch can end with.
const (
	ErrKindSignedOut   = "signed_out"    // the server doesn't accept the token (401)
	ErrKindUnreachable = "unreachable"   // no answer
	ErrKindUnavailable = "unavailable"   // the server answered, but not with a status (404, 5xx)
	ErrKindNoSignIn    = "not_signed_in" // no token on this computer
)

// FetchError is why there is no fresh status.
type FetchError struct {
	Kind    string
	Message string
}

func (e *FetchError) Error() string { return e.Message }

// Fetch asks the server for the status once.
func Fetch(ctx context.Context, client *http.Client, server, token, userAgent string) (*Status, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, server+SessionPath, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("Accept", "application/json")
	if userAgent != "" {
		req.Header.Set("User-Agent", userAgent)
	}
	resp, err := client.Do(req)
	if err != nil {
		return nil, &FetchError{Kind: ErrKindUnreachable, Message: fmt.Sprintf("couldn't reach PathCreators at %s", server)}
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, 256<<10))
	if err != nil {
		return nil, &FetchError{Kind: ErrKindUnreachable, Message: "the answer from PathCreators was cut off"}
	}
	switch {
	case resp.StatusCode == http.StatusUnauthorized:
		return nil, &FetchError{Kind: ErrKindSignedOut, Message: "PathCreators doesn't accept this computer's sign-in any more"}
	case resp.StatusCode != http.StatusOK:
		return nil, &FetchError{Kind: ErrKindUnavailable, Message: fmt.Sprintf("PathCreators couldn't give your team's status (HTTP %d)", resp.StatusCode)}
	}
	var s Status
	if err := json.Unmarshal(body, &s); err != nil || s.Team.Name == "" {
		return nil, &FetchError{Kind: ErrKindUnavailable, Message: "PathCreators sent a status Creator doesn't understand"}
	}
	return &s, nil
}

// --- the cache ------------------------------------------------------------------------------

// CacheFile is the cached status inside the cache folder.
const CacheFile = "session.json"

const lockFile = "session.lock"

// lockStale: a refresh lock older than this belongs to a process that died.
const lockStale = 15 * time.Second

type cacheEntry struct {
	Server    string        `json:"server"`
	Who       string        `json:"who"` // TokenIdentity of the sign-in it was fetched with
	FetchedAt time.Time     `json:"fetched_at"`
	Status    *Status       `json:"status,omitempty"`
	StatusAt  time.Time     `json:"status_at,omitempty"` // when Status was fetched
	Skew      time.Duration `json:"skew_ns,omitempty"`   // server clock minus ours, when fetched
	ErrKind   string        `json:"error_kind,omitempty"`
	ErrMsg    string        `json:"error,omitempty"`
}

// Cache keeps the status on disk so that every caller together asks the server at most once
// per MinMaxAge (or the server's longer max_age_seconds). A failed request is remembered for
// the same time, so a server that is down isn't asked again by every status line refresh.
type Cache struct {
	Dir    string
	Server string
	Who    string // TokenIdentity of the current sign-in ("" without one)
	Now    func() time.Time
	// Fetch asks the server (nil: there is no sign-in on this computer).
	Fetch func(ctx context.Context) (*Status, error)
}

// Result is what Get found.
type Result struct {
	Status *Status       // the latest status Creator has (maybe old: see Fresh)
	Fresh  bool          // fetched within the max age
	Err    *FetchError   // why the last request failed (nil when it didn't)
	Age    time.Duration // how old Status is
}

// Get returns the cached status, asking the server first when the cache is older than the
// max age and no other process is asking right now.
func (c *Cache) Get(ctx context.Context) Result { return c.get(ctx, false) }

// Refresh asks the server now, whatever the cache's age (after something the status shows
// has changed, such as a deploy that just finished). Like Get, a failure keeps the last good
// status, marked as old.
func (c *Cache) Refresh(ctx context.Context) Result { return c.get(ctx, true) }

func (c *Cache) get(ctx context.Context, force bool) Result {
	now := c.Now()
	entry, _ := c.read()
	mine := entry != nil && entry.Server == c.Server && entry.Who == c.Who
	if !force && mine && now.Sub(entry.FetchedAt) < entry.maxAge() && now.Sub(entry.FetchedAt) >= -time.Minute {
		return entry.result(now, true)
	}
	if c.Fetch == nil {
		return Result{Err: &FetchError{Kind: ErrKindNoSignIn, Message: "this computer isn't signed in to PathCreators"}}
	}
	unlock, ok := c.lock(now)
	if !ok {
		if mine {
			return entry.result(now, false)
		}
		return Result{Err: &FetchError{Kind: ErrKindUnavailable, Message: "your team's status is being fetched; try again in a moment"}}
	}
	defer unlock()
	fresh := cacheEntry{Server: c.Server, Who: c.Who, FetchedAt: now}
	s, err := c.Fetch(ctx)
	if err != nil {
		var fe *FetchError
		if !errors.As(err, &fe) {
			fe = &FetchError{Kind: ErrKindUnreachable, Message: err.Error()}
		}
		fresh.ErrKind, fresh.ErrMsg = fe.Kind, fe.Message
		if mine && fe.Kind != ErrKindSignedOut {
			fresh.Status, fresh.Skew, fresh.StatusAt = entry.Status, entry.Skew, entry.StatusAt // the last good one, marked as old
		}
	} else {
		fresh.Status, fresh.Skew, fresh.StatusAt = s, s.ServerTime.Sub(now), now
	}
	_ = c.write(fresh)
	res := fresh.result(now, err == nil)
	return res
}

// Forget removes the cached status (after a sign-in or sign-out).
func (c *Cache) Forget() { _ = os.Remove(filepath.Join(c.Dir, CacheFile)) }

func (e *cacheEntry) maxAge() time.Duration {
	if e.Status == nil {
		return MinMaxAge
	}
	return min(max(time.Duration(e.Status.MaxAge)*time.Second, MinMaxAge), MaxMaxAge)
}

func (e *cacheEntry) result(now time.Time, fresh bool) Result {
	r := Result{Status: e.Status, Fresh: fresh && e.ErrKind == "", Age: now.Sub(e.StatusAt)}
	if e.Status != nil {
		e.Status.clockSkew = e.Skew
	}
	if e.ErrKind != "" {
		r.Err = &FetchError{Kind: e.ErrKind, Message: e.ErrMsg}
	}
	return r
}

func (c *Cache) read() (*cacheEntry, error) {
	data, err := os.ReadFile(filepath.Join(c.Dir, CacheFile))
	if err != nil {
		return nil, err
	}
	var e cacheEntry
	if err := json.Unmarshal(data, &e); err != nil {
		return nil, err
	}
	return &e, nil
}

func (c *Cache) write(e cacheEntry) error {
	if err := os.MkdirAll(c.Dir, 0o700); err != nil {
		return err
	}
	data, err := json.Marshal(e)
	if err != nil {
		return err
	}
	return writeAtomic(filepath.Join(c.Dir, CacheFile), data, 0o600)
}

// lock takes the refresh lock, so that of several processes (status line, hooks, a second
// terminal) only one asks the server. ok is false when another process holds it.
func (c *Cache) lock(now time.Time) (unlock func(), ok bool) {
	if err := os.MkdirAll(c.Dir, 0o700); err != nil {
		return func() {}, true // can't lock: ask anyway, the cache still limits the rate
	}
	path := filepath.Join(c.Dir, lockFile)
	for range 2 {
		f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o600)
		if err == nil {
			f.Close()
			return func() { os.Remove(path) }, true
		}
		if !errors.Is(err, fs.ErrExist) {
			return func() {}, true
		}
		info, err := os.Stat(path)
		if err != nil || now.Sub(info.ModTime()) < lockStale {
			return nil, false
		}
		os.Remove(path) // left by a process that died
	}
	return nil, false
}

// writeAtomic writes a temporary file next to path and renames it over path.
func writeAtomic(path string, data []byte, mode os.FileMode) error {
	tmp, err := os.CreateTemp(filepath.Dir(path), "."+filepath.Base(path)+".*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name())
	if _, err := tmp.Write(data); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Chmod(mode); err != nil && !isWindows() {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), path)
}
