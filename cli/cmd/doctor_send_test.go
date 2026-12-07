package cmd

import (
	"crypto/rand"
	"encoding/json"
	"flag"
	"io"
	"math/big"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"testing"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
)

var updateGolden = flag.Bool("update", false, "rewrite testdata/help_request.golden.json")

// fakeSecret is shaped like a builder token, built at run time (never a real value).
var fakeSecret = "pcb_" + strings.Repeat("Zq9", 15)

// helpInbox records what Creator sent to POST /api/help/creator on the fake server.
type helpInbox struct {
	mu     sync.Mutex
	auth   []string
	bodies []map[string]any
	status int
	answer any
}

func (h *helpInbox) handler(w http.ResponseWriter, r *http.Request) {
	raw, _ := io.ReadAll(r.Body)
	var body map[string]any
	_ = json.Unmarshal(raw, &body)
	h.mu.Lock()
	h.auth = append(h.auth, r.Header.Get("Authorization"))
	h.bodies = append(h.bodies, body)
	status, answer := h.status, h.answer
	h.mu.Unlock()
	writeJSON(w, status, answer)
}

// withHelpInbox signs this computer in on the fake server and adds the help endpoint to it.
func withHelpInbox(t *testing.T, status int, answer any) (*fakePathCreators, *helpInbox) {
	t.Helper()
	f := signedIn(t, "ok")
	h := &helpInbox{status: status, answer: answer}
	f.srv.Config.Handler.(*http.ServeMux).HandleFunc("POST "+helpRequestPath, h.handler)
	return f, h
}

var created = map[string]any{
	"id": "r1", "status": "open", "redactions": 0, "team_page_url": "http://127.0.0.1:5173/teams/t1",
}

func TestDoctorSendPostsTheReportWithTheBuilderToken(t *testing.T) {
	f, h := withHelpInbox(t, http.StatusCreated, created)
	secretCheck := stubCheck{"claude-settings", framework.Result{
		Status: framework.Warn, Message: "Saw Authorization: Bearer " + fakeSecret, Fix: "Run creator setup.",
	}}
	useChecks(t, okCheck, secretCheck)

	code, out, errOut := run2(t, "doctor", "--send", "--message", "Claude won't start. My token is "+fakeSecret)
	if code != 0 {
		t.Fatalf("exit %d\n%s\n%s", code, out, errOut)
	}
	for _, want := range []string{"[WARN] Check claude-settings", "Sent. Your event's organisers have your request", "Follow it on your team page: http://127.0.0.1:5173/teams/t1"} {
		if !strings.Contains(out, want) {
			t.Errorf("output missing %q:\n%s", want, out)
		}
	}
	if len(h.bodies) != 1 {
		t.Fatalf("sent %d requests, want 1", len(h.bodies))
	}
	if h.auth[0] != "Bearer "+f.issued[0] {
		t.Errorf("Authorization = %q, want the saved builder token", h.auth[0])
	}
	sent, _ := json.Marshal(h.bodies[0])
	if strings.Contains(string(sent), fakeSecret) {
		t.Fatalf("the token left the computer: %s", sent)
	}
	if got := h.bodies[0]["message"]; got != "Claude won't start. My token is [removed]" {
		t.Errorf("message = %q", got)
	}
	report := h.bodies[0]["doctor_report"].(map[string]any)
	if report["overall"] != "warn" || report["creator_version"] == "" || len(report["checks"].([]any)) != 2 {
		t.Errorf("doctor_report = %v", report)
	}
}

func TestDoctorSendExplainsWhatWentWrong(t *testing.T) {
	cases := map[string]struct {
		status int
		answer any
		want   string
	}{
		"rate limited": {429, map[string]any{"detail": map[string]string{"code": "too_many_requests", "message": "You've sent several help requests in a short time."}}, "You've sent several help requests in a short time."},
		"signed out":   {401, map[string]any{"detail": map[string]string{"code": "not_signed_in"}}, "doesn't accept this computer's sign-in"},
		"server error": {500, map[string]any{}, "PathCreators answered 500"},
	}
	for name, tc := range cases {
		t.Run(name, func(t *testing.T) {
			_, h := withHelpInbox(t, tc.status, tc.answer)
			useChecks(t, okCheck)
			code, _, errOut := run2(t, "doctor", "--send")
			if code != 1 || !strings.Contains(errOut, "Your report wasn't sent") || !strings.Contains(errOut, tc.want) {
				t.Fatalf("exit %d, stderr %q", code, errOut)
			}
			if len(h.bodies) != 1 {
				t.Fatalf("sent %d requests", len(h.bodies))
			}
		})
	}
}

func TestDoctorSendNeedsASignIn(t *testing.T) {
	quickSignIn(t)
	newFake(t, "ok")
	useChecks(t, okCheck)
	code, _, errOut := execute(t, "doctor", "--send")
	if code != 1 || !strings.Contains(errOut, "isn't signed in") || !strings.Contains(errOut, "creator login") {
		t.Fatalf("exit %d, stderr %q", code, errOut)
	}
}

func TestDoctorWithoutSendSendsNothing(t *testing.T) {
	_, h := withHelpInbox(t, http.StatusCreated, created)
	useChecks(t, okCheck)
	if code, out, _ := run2(t, "doctor"); code != 0 || strings.Contains(out, "Sent.") {
		t.Fatalf("exit %d\n%s", code, out)
	}
	if len(h.bodies) != 0 {
		t.Fatalf("sent %d requests without --send", len(h.bodies))
	}
}

// The request body is a contract with the server: the backend's demo test
// (backend/tests/db/test_help_requests.py) sends this exact file. Regenerate with
// go test ./cmd -run TestHelpRequestGolden -update
func TestHelpRequestGolden(t *testing.T) {
	rep := framework.Report{Overall: framework.Fail, Checks: []framework.CheckResult{
		{ID: "signin", Title: "Sign-in", Result: framework.Result{Status: framework.OK, Message: "Signed in as Daniel on team Lamplight, accepted by PathCreators."}},
		{ID: "gateway", Title: "AI gateway", Result: framework.Result{Status: framework.Fail, Message: "The AI gateway at https://ai.pathcreators.test didn't answer.", Fix: "Check your internet connection, then run creator doctor again."}},
		{ID: "quota", Title: "Team AI quota", Result: framework.Result{Status: framework.Warn, Message: "Your team has used 85% of its AI quota.", Fix: "Ask an organiser whether your team can get more."}},
		{ID: "claude-code", Title: "Claude Code", Result: framework.Result{Status: framework.Skip, Message: "Not checked: Claude Code isn't installed yet."}},
	}}
	got, err := json.MarshalIndent(buildHelpRequest(rep, "Claude Code says it can't reach the gateway."), "", "  ")
	if err != nil {
		t.Fatal(err)
	}
	got = append(got, '\n')
	path := filepath.Join("testdata", "help_request.golden.json")
	if *updateGolden {
		if err := os.WriteFile(path, got, 0o644); err != nil {
			t.Fatal(err)
		}
	}
	want, err := os.ReadFile(path)
	if err != nil {
		t.Fatalf("%v (run with -update to create it)", err)
	}
	if string(got) != string(want) {
		t.Fatalf("help request body changed; if on purpose, run with -update and update the server.\ngot:\n%s\nwant:\n%s", got, want)
	}
}

// secretVectors is testdata/secret_vectors.json, shared with the server's tests.
type secretVectors struct {
	Scrub []struct {
		Name    string   `json:"name"`
		Value   []string `json:"value"`
		Literal bool     `json:"literal"`
		Context string   `json:"context"`
		Expect  string   `json:"expect"`
	} `json:"scrub"`
	Keep []string `json:"keep"`
}

var placeholder = regexp.MustCompile(`\{(alnum|hex|b64url|digits|upper):(\d+)\}`)

var alphabets = map[string]string{
	"alnum":  "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789",
	"hex":    "0123456789abcdef",
	"b64url": "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_",
	"digits": "0123456789",
	"upper":  "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
}

// buildValue joins a vector's parts, each {kind:N} replaced by N random characters.
func buildValue(t *testing.T, parts []string) string {
	t.Helper()
	var b strings.Builder
	for _, part := range parts {
		b.WriteString(placeholder.ReplaceAllStringFunc(part, func(m string) string {
			sub := placeholder.FindStringSubmatch(m)
			n, _ := strconv.Atoi(sub[2])
			alphabet := alphabets[sub[1]]
			out := make([]byte, n)
			for i := range out {
				k, err := rand.Int(rand.Reader, big.NewInt(int64(len(alphabet))))
				if err != nil {
					t.Fatal(err)
				}
				out[i] = alphabet[k.Int64()]
			}
			return string(out)
		}))
	}
	return b.String()
}

func loadVectors(t *testing.T) secretVectors {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join("testdata", "secret_vectors.json"))
	if err != nil {
		t.Fatal(err)
	}
	var v secretVectors
	if err := json.Unmarshal(raw, &v); err != nil {
		t.Fatal(err)
	}
	if len(v.Scrub) == 0 || len(v.Keep) == 0 {
		t.Fatal("no vectors")
	}
	return v
}

func TestScrubSecretsSharedVectors(t *testing.T) {
	v := loadVectors(t)
	for _, vec := range v.Scrub {
		t.Run(vec.Name, func(t *testing.T) {
			value := buildValue(t, vec.Value)
			text := strings.ReplaceAll(vec.Context, "{secret}", value)
			var literals []string
			if vec.Literal {
				literals = []string{value}
			}
			got := scrubSecrets(text, literals...)
			if got != vec.Expect {
				t.Errorf("scrubSecrets() = %q, want %q", got, vec.Expect)
			}
			if strings.Contains(got, value) {
				t.Errorf("the secret survived: %q", got)
			}
		})
	}
	for _, text := range v.Keep {
		if got := scrubSecrets(text); got != text {
			t.Errorf("ordinary text changed: %q -> %q", text, got)
		}
	}
}

func TestSendRemovesThisComputersTokenWhateverItsShape(t *testing.T) {
	token := buildValue(t, []string{"{b64url:30}"})
	rep := framework.Report{Overall: framework.Warn, Checks: []framework.CheckResult{
		{ID: "x", Title: "X " + token, Result: framework.Result{Status: framework.Warn, Message: "saw " + token, Fix: token}},
	}}
	body, _ := json.Marshal(buildHelpRequest(rep, "it is "+token, token))
	if strings.Contains(string(body), token) {
		t.Fatalf("the token left the computer: %s", body)
	}
}
