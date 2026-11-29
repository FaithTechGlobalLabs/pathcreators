package signin

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptest"
	"sync"
	"testing"
	"time"
)

// fakeServer answers the token endpoint from a script of RFC 8628 answers.
type fakeServer struct {
	mu      sync.Mutex
	answers []string // "authorization_pending", "slow_down", ..., "ok"
	polls   int
	forms   []map[string]string
}

func (f *fakeServer) handler(t *testing.T) http.Handler {
	mux := http.NewServeMux()
	mux.HandleFunc("POST /api/creator/device/code", func(w http.ResponseWriter, r *http.Request) {
		_ = r.ParseForm()
		if r.PostForm.Get("client_id") != ClientID {
			w.WriteHeader(401)
			_ = json.NewEncoder(w).Encode(map[string]string{"error": "invalid_client"})
			return
		}
		_ = json.NewEncoder(w).Encode(DeviceCode{
			DeviceCode: "dc-1", UserCode: "WDJB-MJHT", VerificationURI: "http://" + r.Host + "/device",
			VerificationURIComplete: "http://" + r.Host + "/device#code=WDJB-MJHT", ExpiresIn: 600, Interval: 5,
		})
	})
	mux.HandleFunc("POST /api/creator/device/token", func(w http.ResponseWriter, r *http.Request) {
		_ = r.ParseForm()
		f.mu.Lock()
		defer f.mu.Unlock()
		f.forms = append(f.forms, map[string]string{
			"grant_type": r.PostForm.Get("grant_type"), "device_code": r.PostForm.Get("device_code"), "client_id": r.PostForm.Get("client_id"),
		})
		answer := f.answers[min(f.polls, len(f.answers)-1)]
		f.polls++
		if answer == "ok" {
			_ = json.NewEncoder(w).Encode(map[string]any{
				"access_token": "pcb_test", "token_type": "Bearer", "expires_in": 3600,
				"expires_at": "2026-12-01T23:30:00Z",
				"builder":    map[string]string{"display_name": "Daniel", "email": "daniel@example.org"},
				"team":       map[string]string{"id": "t1", "name": "Lamplight", "status": "approved"},
				"event":      map[string]string{"id": "e1", "name": "Build Night"},
			})
			return
		}
		if answer == "500" {
			w.WriteHeader(500)
			return
		}
		w.WriteHeader(400)
		_ = json.NewEncoder(w).Encode(map[string]string{"error": answer, "error_description": "x"})
	})
	mux.HandleFunc("GET /api/creator/me", func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Authorization") != "Bearer pcb_test" {
			w.WriteHeader(401)
			_, _ = w.Write([]byte(`{"detail":{"code":"not_signed_in","message":"no"}}`))
			return
		}
		_ = json.NewEncoder(w).Encode(map[string]any{"builder": map[string]string{"display_name": "Daniel"}, "team": map[string]string{"name": "Lamplight"}, "ai_access": true})
	})
	return mux
}

type sleepRecorder struct{ waits []time.Duration }

func (s *sleepRecorder) sleep(ctx context.Context, d time.Duration) error {
	s.waits = append(s.waits, d)
	return ctx.Err()
}

func run(t *testing.T, answers ...string) (TokenResponse, *sleepRecorder, *fakeServer, error) {
	t.Helper()
	f := &fakeServer{answers: answers}
	srv := httptest.NewServer(f.handler(t))
	t.Cleanup(srv.Close)
	c := NewClient(srv.URL, "creator/test")
	dc, err := c.StartDevice(context.Background(), "Creator test", "laptop")
	if err != nil {
		t.Fatal(err)
	}
	rec := &sleepRecorder{}
	clock := time.Date(2026, 12, 1, 18, 0, 0, 0, time.UTC)
	now := func() time.Time { clock = clock.Add(time.Second); return clock }
	tok, err := c.WaitForToken(context.Background(), dc, rec.sleep, now)
	return tok, rec, f, err
}

func TestWaitsAndSlowsDownAsTold(t *testing.T) {
	tok, rec, f, err := run(t, "authorization_pending", "slow_down", "authorization_pending", "ok")
	if err != nil {
		t.Fatal(err)
	}
	if tok.AccessToken != "pcb_test" || tok.Team.Name != "Lamplight" {
		t.Fatalf("token = %+v", tok)
	}
	want := []time.Duration{5 * time.Second, 5 * time.Second, 10 * time.Second, 10 * time.Second}
	if len(rec.waits) != len(want) {
		t.Fatalf("waits = %v, want %v", rec.waits, want)
	}
	for i := range want {
		if rec.waits[i] != want[i] {
			t.Fatalf("waits = %v, want %v", rec.waits, want)
		}
	}
	for _, form := range f.forms {
		if form["grant_type"] != GrantType || form["device_code"] != "dc-1" || form["client_id"] != ClientID {
			t.Fatalf("poll form = %v", form)
		}
	}
}

func TestDeniedAndExpired(t *testing.T) {
	if _, _, _, err := run(t, "authorization_pending", "access_denied"); !errors.Is(err, ErrDenied) {
		t.Fatalf("err = %v, want ErrDenied", err)
	}
	if _, _, _, err := run(t, "expired_token"); !errors.Is(err, ErrExpired) {
		t.Fatalf("err = %v, want ErrExpired", err)
	}
	var oauth *OAuthError
	if _, _, _, err := run(t, "invalid_client"); !errors.As(err, &oauth) || oauth.Code != "invalid_client" {
		t.Fatalf("err = %v, want invalid_client", err)
	}
}

func TestServerTroubleIsRetriedUntilTheCodeExpires(t *testing.T) {
	if _, _, _, err := run(t, "500"); err == nil {
		t.Fatal("a 5xx answer is reported, not retried")
	}
	f := &fakeServer{answers: []string{"ok"}}
	srv := httptest.NewServer(f.handler(t))
	addr := srv.URL
	srv.Close() // nothing listens any more: every poll is a network error
	c := NewClient(addr, "creator/test")
	rec := &sleepRecorder{}
	clock := time.Now()
	now := func() time.Time { clock = clock.Add(time.Minute); return clock }
	_, err := c.WaitForToken(context.Background(), DeviceCode{DeviceCode: "x", ExpiresIn: 300, Interval: 5}, rec.sleep, now)
	if !errors.Is(err, ErrExpired) {
		t.Fatalf("err = %v, want ErrExpired after retrying", err)
	}
	if len(rec.waits) < 3 {
		t.Fatalf("expected several retries, got %d", len(rec.waits))
	}
}

func TestCancelStopsWaiting(t *testing.T) {
	f := &fakeServer{answers: []string{"authorization_pending"}}
	srv := httptest.NewServer(f.handler(t))
	t.Cleanup(srv.Close)
	c := NewClient(srv.URL, "")
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	_, err := c.WaitForToken(ctx, DeviceCode{DeviceCode: "dc-1", Interval: 1, ExpiresIn: 60}, Sleep, time.Now)
	if !errors.Is(err, context.Canceled) {
		t.Fatalf("err = %v", err)
	}
}

func TestWhoAmIUnauthorized(t *testing.T) {
	f := &fakeServer{answers: []string{"ok"}}
	srv := httptest.NewServer(f.handler(t))
	t.Cleanup(srv.Close)
	c := NewClient(srv.URL, "")
	if _, err := c.WhoAmI(context.Background(), "pcb_wrong"); !errors.Is(err, ErrUnauthorized) {
		t.Fatalf("err = %v", err)
	}
	me, err := c.WhoAmI(context.Background(), "pcb_test")
	if err != nil || me.Team.Name != "Lamplight" || !me.AIAccess {
		t.Fatalf("me = %+v, %v", me, err)
	}
}

func TestCredentialExpiry(t *testing.T) {
	now := time.Date(2026, 12, 1, 12, 0, 0, 0, time.UTC)
	c := FromToken("https://pc.example", TokenResponse{AccessToken: "pcb_x", ExpiresAt: now.Add(time.Hour)}, now)
	if c.Expired(now) || !c.Expired(now.Add(time.Hour)) {
		t.Fatal("expiry is wrong")
	}
}
