// Package signin connects Creator to a builder's PathCreators account with the
// OAuth 2.0 device flow (RFC 8628), and keeps the resulting builder token.
//
// The flow: StartDevice asks the server for a device code and a short user
// code; the builder opens the verification address in a browser where they
// are signed in to PathCreators, checks the code and approves; WaitForToken
// polls until the server hands over the builder token. No password is ever
// typed into the terminal (INS-02).
//
// The token is saved with Vault in the OS credential store (package keychain).
// It is printed only by "creator token", for Claude Code's apiKeyHelper.
package signin

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/keychain"
)

// ClientID is Creator's OAuth client id (a public client; not a secret).
const ClientID = "creator"

// GrantType is the RFC 8628 device code grant.
const GrantType = "urn:ietf:params:oauth:grant-type:device_code"

const (
	defaultInterval = 5 * time.Second
	slowDownStep    = 5 * time.Second
	maxBodyBytes    = 1 << 20
)

var (
	// ErrDenied means the sign-in was denied in the browser, or the account
	// can't sign in for that team (not a builder, team not approved).
	ErrDenied = errors.New("the sign-in was denied")
	// ErrExpired means nobody approved the code in time.
	ErrExpired = errors.New("the sign-in code expired")
	// ErrUnauthorized means the server no longer accepts the saved token.
	ErrUnauthorized = errors.New("the saved sign-in is not valid any more")
)

// OAuthError is an RFC 6749 §5.2 error answer.
type OAuthError struct {
	Code        string `json:"error"`
	Description string `json:"error_description"`
	Status      int    `json:"-"`
}

func (e *OAuthError) Error() string {
	if e.Description != "" {
		return e.Description
	}
	return e.Code
}

// DeviceCode is the RFC 8628 §3.2 device authorization response.
type DeviceCode struct {
	DeviceCode              string `json:"device_code"`
	UserCode                string `json:"user_code"`
	VerificationURI         string `json:"verification_uri"`
	VerificationURIComplete string `json:"verification_uri_complete"`
	ExpiresIn               int    `json:"expires_in"`
	Interval                int    `json:"interval"`
}

// Builder, Team and Event describe who a token belongs to.
type Builder struct {
	ID          string `json:"id"`
	DisplayName string `json:"display_name"`
	Email       string `json:"email"`
}

// Team is the builder's team.
type Team struct {
	ID     string `json:"id"`
	Name   string `json:"name"`
	Status string `json:"status"`
}

// Event is the team's event and its AI window.
type Event struct {
	ID             string    `json:"id"`
	Name           string    `json:"name"`
	WindowOpensAt  time.Time `json:"window_opens_at"`
	WindowClosesAt time.Time `json:"window_closes_at"`
}

// TokenResponse is what the token endpoint returns once approved.
type TokenResponse struct {
	AccessToken string `json:"access_token"`
	TokenType   string `json:"token_type"`
	ExpiresIn   int    `json:"expires_in"`
	// ExpiresAt is the hard cap: the token never works after it.
	ExpiresAt time.Time `json:"expires_at"`
	// AccessEndsAt is the event's current window close plus grace; it moves with the window.
	AccessEndsAt time.Time `json:"access_ends_at"`
	Builder      Builder   `json:"builder"`
	Team         Team      `json:"team"`
	Event        Event     `json:"event"`
}

// WhoAmI is GET /api/creator/me.
type WhoAmI struct {
	Builder      Builder   `json:"builder"`
	Team         Team      `json:"team"`
	Event        Event     `json:"event"`
	TokenID      string    `json:"token_id"`
	SignedInAt   time.Time `json:"signed_in_at"`
	ExpiresAt    time.Time `json:"expires_at"`
	AccessEndsAt time.Time `json:"access_ends_at"`
	ClientName   string    `json:"client_name"`
	DeviceName   string    `json:"device_name"`
	AIAccess     bool      `json:"ai_access"`
}

// Client talks to one PathCreators server.
type Client struct {
	Server    string
	HTTP      *http.Client
	UserAgent string
}

// NewClient returns a client for server (already normalised, no trailing slash).
func NewClient(server, userAgent string) *Client {
	return &Client{Server: server, HTTP: &http.Client{Timeout: 30 * time.Second}, UserAgent: userAgent}
}

func (c *Client) do(req *http.Request, out any) (int, error) {
	req.Header.Set("Accept", "application/json")
	if c.UserAgent != "" {
		req.Header.Set("User-Agent", c.UserAgent)
	}
	resp, err := c.HTTP.Do(req)
	if err != nil {
		return 0, fmt.Errorf("can't reach PathCreators at %s: %w", c.Server, err)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, maxBodyBytes))
	if err != nil {
		return resp.StatusCode, err
	}
	if resp.StatusCode >= 200 && resp.StatusCode < 300 {
		if out != nil && len(body) > 0 {
			if err := json.Unmarshal(body, out); err != nil {
				return resp.StatusCode, fmt.Errorf("PathCreators sent an answer Creator doesn't understand: %w", err)
			}
		}
		return resp.StatusCode, nil
	}
	oauth := &OAuthError{Status: resp.StatusCode}
	if json.Unmarshal(body, oauth) == nil && oauth.Code != "" {
		return resp.StatusCode, oauth
	}
	var problem struct {
		Detail struct {
			Code    string `json:"code"`
			Message string `json:"message"`
		} `json:"detail"`
	}
	if json.Unmarshal(body, &problem) == nil && problem.Detail.Code != "" {
		return resp.StatusCode, &OAuthError{Code: problem.Detail.Code, Description: problem.Detail.Message, Status: resp.StatusCode}
	}
	return resp.StatusCode, &OAuthError{Code: fmt.Sprintf("http_%d", resp.StatusCode), Description: fmt.Sprintf("PathCreators answered %s", resp.Status), Status: resp.StatusCode}
}

func (c *Client) postForm(ctx context.Context, path string, form url.Values, out any) (int, error) {
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, c.Server+path, strings.NewReader(form.Encode()))
	if err != nil {
		return 0, err
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	return c.do(req, out)
}

// StartDevice asks for a device code and a user code (RFC 8628 §3.1).
func (c *Client) StartDevice(ctx context.Context, clientName, deviceName string) (DeviceCode, error) {
	var dc DeviceCode
	form := url.Values{"client_id": {ClientID}, "client_name": {clientName}}
	if deviceName != "" {
		form.Set("device_name", deviceName)
	}
	_, err := c.postForm(ctx, "/api/creator/device/code", form, &dc)
	if err != nil {
		return dc, err
	}
	if dc.DeviceCode == "" || dc.UserCode == "" || dc.VerificationURI == "" {
		return dc, errors.New("PathCreators sent an incomplete sign-in code")
	}
	return dc, nil
}

// PollToken asks once whether the code was approved (RFC 8628 §3.4).
// Until it is, the error is an *OAuthError with Code "authorization_pending"
// or "slow_down".
func (c *Client) PollToken(ctx context.Context, deviceCode string) (TokenResponse, error) {
	var tok TokenResponse
	form := url.Values{"grant_type": {GrantType}, "device_code": {deviceCode}, "client_id": {ClientID}}
	_, err := c.postForm(ctx, "/api/creator/device/token", form, &tok)
	if err == nil && tok.AccessToken == "" {
		err = errors.New("PathCreators approved the sign-in but sent no token")
	}
	return tok, err
}

// Sleeper waits d or until ctx is done. Tests replace it.
type Sleeper func(ctx context.Context, d time.Duration) error

// Sleep is the real Sleeper.
func Sleep(ctx context.Context, d time.Duration) error {
	t := time.NewTimer(d)
	defer t.Stop()
	select {
	case <-ctx.Done():
		return ctx.Err()
	case <-t.C:
		return nil
	}
}

// WaitForToken polls at the interval the server asked for, slowing down when
// told to, until the sign-in is approved, denied or expired, or ctx ends.
// A dropped connection is retried until the code expires.
func (c *Client) WaitForToken(ctx context.Context, dc DeviceCode, sleep Sleeper, now func() time.Time) (TokenResponse, error) {
	interval := time.Duration(dc.Interval) * time.Second
	if interval <= 0 {
		interval = defaultInterval
	}
	expires := dc.ExpiresIn
	if expires <= 0 {
		expires = 600
	}
	deadline := now().Add(time.Duration(expires) * time.Second)
	for {
		if err := sleep(ctx, interval); err != nil {
			return TokenResponse{}, err
		}
		tok, err := c.PollToken(ctx, dc.DeviceCode)
		if err == nil {
			return tok, nil
		}
		var oauth *OAuthError
		switch {
		case errors.As(err, &oauth) && oauth.Code == "authorization_pending":
		case errors.As(err, &oauth) && oauth.Code == "slow_down":
			interval += slowDownStep
		case errors.As(err, &oauth) && oauth.Code == "access_denied":
			return TokenResponse{}, ErrDenied
		case errors.As(err, &oauth) && (oauth.Code == "expired_token" || oauth.Code == "invalid_grant"):
			return TokenResponse{}, ErrExpired
		case errors.As(err, &oauth):
			return TokenResponse{}, err
		default:
			if ctx.Err() != nil {
				return TokenResponse{}, ctx.Err()
			}
			// Network trouble: keep trying until the code expires.
		}
		if !now().Before(deadline) {
			return TokenResponse{}, ErrExpired
		}
	}
}

func (c *Client) withToken(ctx context.Context, method, path, token string, out any) error {
	req, err := http.NewRequestWithContext(ctx, method, c.Server+path, nil)
	if err != nil {
		return err
	}
	req.Header.Set("Authorization", "Bearer "+token)
	status, err := c.do(req, out)
	if status == http.StatusUnauthorized {
		return ErrUnauthorized
	}
	return err
}

// WhoAmI asks the server who token belongs to.
func (c *Client) WhoAmI(ctx context.Context, token string) (WhoAmI, error) {
	var me WhoAmI
	err := c.withToken(ctx, http.MethodGet, "/api/creator/me", token, &me)
	return me, err
}

// Logout revokes token on the server.
func (c *Client) Logout(ctx context.Context, token string) error {
	return c.withToken(ctx, http.MethodPost, "/api/creator/logout", token, nil)
}

// Credential is what Creator keeps after signing in: the token plus enough to
// say who it is for without asking the server.
type Credential struct {
	Server string `json:"server"`
	Token  string `json:"token"`
	// ExpiresAt is the token's hard cap; AccessEndsAt was the window close + grace at sign-in
	// (the server follows later window changes, so ask it with "creator whoami").
	ExpiresAt    time.Time `json:"expires_at"`
	AccessEndsAt time.Time `json:"access_ends_at"`
	SignedInAt   time.Time `json:"signed_in_at"`
	Builder      string    `json:"builder"`
	Email        string    `json:"email,omitempty"`
	TeamID       string    `json:"team_id"`
	Team         string    `json:"team"`
	EventID      string    `json:"event_id"`
	Event        string    `json:"event"`
}

// Expired reports whether the token's end has passed.
func (c Credential) Expired(now time.Time) bool { return !now.Before(c.ExpiresAt) }

// FromToken turns a token answer into a Credential.
func FromToken(server string, tok TokenResponse, now time.Time) Credential {
	return Credential{
		Server:       server,
		Token:        tok.AccessToken,
		ExpiresAt:    tok.ExpiresAt,
		AccessEndsAt: tok.AccessEndsAt,
		SignedInAt:   now.UTC(),
		Builder:      tok.Builder.DisplayName,
		Email:        tok.Builder.Email,
		TeamID:       tok.Team.ID,
		Team:         tok.Team.Name,
		EventID:      tok.Event.ID,
		Event:        tok.Event.Name,
	}
}

// Vault keeps one Credential per server in a keychain.Store.
type Vault struct{ Store *keychain.Store }

// Save stores cred and says where.
func (v Vault) Save(cred Credential) (keychain.Kind, error) {
	data, err := json.Marshal(cred)
	if err != nil {
		return "", err
	}
	return v.Store.Set(cred.Server, string(data))
}

// Load returns the saved credential for server, or keychain.ErrNotFound.
func (v Vault) Load(server string) (Credential, keychain.Kind, error) {
	var cred Credential
	raw, kind, err := v.Store.Get(server)
	if err != nil {
		return cred, "", err
	}
	if err := json.Unmarshal([]byte(raw), &cred); err != nil || cred.Token == "" {
		return cred, kind, fmt.Errorf("the saved sign-in is damaged; run \"creator login\" again")
	}
	return cred, kind, nil
}

// Delete forgets the credential for server.
func (v Vault) Delete(server string) error { return v.Store.Delete(server) }
