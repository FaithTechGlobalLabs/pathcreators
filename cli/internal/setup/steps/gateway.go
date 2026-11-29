package steps

// Where Claude Code should send its requests: the PathCreators AI gateway.
//
// The server says (GET /api/gateway/client-config), and Creator checks the answer before
// writing it into Claude Code's settings, because whatever is there receives the builder's
// token on every request:
//
//   - https, except plain http on this computer when the server is also on this computer;
//   - the host is gateway.<server host>, or another name in the server's own zone (a
//     subdomain of the server host's parent domain, when that parent has two labels or
//     more: gateway.faithtech.com for pathcreators.faithtech.com, never a bare ".com").
//
// For local development an explicit override is allowed ("creator config gateway <url>",
// saved in gateway.json next to config.json); setup then warns that it is not checked.

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/faithtech/pathcreators/cli/internal/config"
)

const gatewayOverrideFile = "gateway.json"

type gatewayOverride struct {
	URL string `json:"url"`
}

// SetGatewayOverride saves (or, with "", clears) the gateway address setup should use instead
// of the server's answer. For local development; setup warns when one is set.
func SetGatewayOverride(dir, raw string) (string, error) {
	path := filepath.Join(dir, gatewayOverrideFile)
	if raw == "" {
		if err := os.Remove(path); err != nil && !errors.Is(err, fs.ErrNotExist) {
			return "", err
		}
		return "", nil
	}
	gateway, err := config.NormaliseServer(raw) // https, or http on this computer only
	if err != nil {
		return "", err
	}
	if err := config.PrivateDir(dir); err != nil {
		return "", err
	}
	data, _ := json.Marshal(gatewayOverride{URL: gateway})
	return gateway, writeFileAtomic(path, append(data, '\n'), 0o600)
}

// GatewayOverride is the saved override, or "".
func GatewayOverride(dir string) (string, error) {
	data, err := os.ReadFile(filepath.Join(dir, gatewayOverrideFile))
	if errors.Is(err, fs.ErrNotExist) {
		return "", nil
	}
	if err != nil {
		return "", err
	}
	var o gatewayOverride
	if err := json.Unmarshal(data, &o); err != nil {
		return "", fmt.Errorf("%s is damaged; run: creator config gateway --clear", filepath.Join(dir, gatewayOverrideFile))
	}
	return o.URL, nil
}

// gatewayTarget is the gateway address and whether it came from a local override.
type gatewayTarget struct {
	url      string
	override bool
}

// findGateway returns the gateway address: the local override, else the server's answer,
// checked by checkGateway.
func findGateway(ctx context.Context, m *machine) (gatewayTarget, error) {
	override, err := GatewayOverride(m.creatorDir)
	if err != nil {
		return gatewayTarget{}, err
	}
	if override != "" {
		return gatewayTarget{url: override, override: true}, nil
	}
	server, err := config.Server("", m.creatorDir)
	if err != nil {
		return gatewayTarget{}, err
	}
	answer, err := askServer(ctx, server)
	if err != nil {
		return gatewayTarget{}, err
	}
	gateway, err := checkGateway(server, answer)
	if err != nil {
		return gatewayTarget{}, err
	}
	return gatewayTarget{url: gateway}, nil
}

func askServer(ctx context.Context, server string) (string, error) {
	ctx, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, server+"/api/gateway/client-config", nil)
	if err != nil {
		return "", err
	}
	req.Header.Set("Accept", "application/json")
	client := &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error {
		return http.ErrUseLastResponse // an answer from somewhere else is not the server's
	}}
	resp, err := client.Do(req)
	if err != nil {
		return "", fmt.Errorf("couldn't reach PathCreators at %s to find the AI gateway: %w", server, err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return "", fmt.Errorf("the PathCreators server at %s didn't say where the AI gateway is (HTTP %d); ask an organiser", server, resp.StatusCode)
	}
	var body struct {
		BaseURL string `json:"base_url"`
	}
	if err := json.NewDecoder(io.LimitReader(resp.Body, 64*1024)).Decode(&body); err != nil {
		return "", fmt.Errorf("the PathCreators server sent an answer we couldn't read: %w", err)
	}
	return body.BaseURL, nil
}

// checkGateway accepts the server's gateway address only if it belongs to the server (see
// the package comment). It returns the address without a trailing slash.
func checkGateway(server, raw string) (string, error) {
	refuse := func(why string) (string, error) {
		return "", fmt.Errorf("the PathCreators server named %q as its AI gateway, but %s, so setup won't send your sign-in there. Ask an organiser (for local development: creator config gateway <address>)", raw, why)
	}
	s, err := url.Parse(server)
	if err != nil {
		return "", err
	}
	g, err := url.Parse(strings.TrimSpace(raw))
	if err != nil || g.Host == "" || g.User != nil || g.RawQuery != "" || g.Fragment != "" {
		return refuse("that isn't a plain web address")
	}
	serverHost, gatewayHost := strings.ToLower(s.Hostname()), strings.ToLower(g.Hostname())
	switch {
	case g.Scheme == "https":
	case g.Scheme == "http" && isLoopback(gatewayHost) && isLoopback(serverHost):
	default:
		return refuse("it doesn't use https")
	}
	if isLoopback(gatewayHost) != isLoopback(serverHost) {
		return refuse("it isn't on the same computer as the server")
	}
	if !isLoopback(gatewayHost) && !inZone(gatewayHost, serverHost) {
		return refuse(fmt.Sprintf("it isn't gateway.%s or another address in the server's own domain", serverHost))
	}
	return strings.TrimRight(g.Scheme+"://"+g.Host+g.Path, "/"), nil
}

func inZone(gatewayHost, serverHost string) bool {
	if net.ParseIP(serverHost) != nil || net.ParseIP(gatewayHost) != nil {
		return false // no zones for bare IP addresses
	}
	if gatewayHost == "gateway."+serverHost || strings.HasSuffix(gatewayHost, "."+serverHost) {
		return true
	}
	_, parent, ok := strings.Cut(serverHost, ".")
	if !ok || !strings.Contains(parent, ".") {
		return false // the parent would be a top-level domain such as "com"
	}
	return strings.HasSuffix(gatewayHost, "."+parent)
}

func isLoopback(host string) bool {
	if host == "localhost" {
		return true
	}
	ip := net.ParseIP(host)
	return ip != nil && ip.IsLoopback()
}
