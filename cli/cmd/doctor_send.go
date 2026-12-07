package cmd

// "creator doctor --send" (E11.S2, INS-10, TBX-04): after the checks, send the report to the
// event's organisers as a help request, with an optional --message. The server adds the team
// context, checks the report's shape and size, and removes anything that looks like a secret;
// Creator scrubs the text first with the same rules (doctor_scrub.go), and removes its own
// builder token wherever it appears, so nothing secret leaves this computer by mistake.

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/estephanbe/pathcreators/cli/internal/version"
	"github.com/spf13/cobra"
)

// helpRequestPath is where Creator sends help requests (backend: pathcreators/api/help.py).
const helpRequestPath = "/api/help/creator"

// maxHelpMessage matches the server's limit on the message.
const maxHelpMessage = 2000

// sendTimeout bounds the whole request, so a slow network can't hang the terminal.
const sendTimeout = 20 * time.Second

type sendOptions struct {
	send    bool
	message string
}

// addSendFlags adds --send and --message to the doctor command.
func addSendFlags(cmd *cobra.Command, opts *sendOptions) {
	cmd.Flags().BoolVar(&opts.send, "send", false, "send this report to your event's organisers with a help request")
	cmd.Flags().StringVar(&opts.message, "message", "", "with --send: say what you were trying to do and what went wrong")
}

// helpRequest is the body of POST /api/help/creator.
type helpRequest struct {
	Message      string     `json:"message,omitempty"`
	DoctorReport jsonReport `json:"doctor_report"`
}

// helpCreated is the part of the server's answer Creator shows.
type helpCreated struct {
	ID          string `json:"id"`
	Status      string `json:"status"`
	Redactions  int    `json:"redactions"`
	TeamPageURL string `json:"team_page_url"`
}

// buildHelpRequest is what --send sends: the report and the message, scrubbed of secret
// shapes and of literals (the builder token sending it), then cut to the server's limits.
func buildHelpRequest(rep framework.Report, message string, literals ...string) helpRequest {
	clean := framework.Report{Overall: rep.Overall, Checks: make([]framework.CheckResult, 0, len(rep.Checks))}
	for _, c := range rep.Checks {
		c.Title = scrubSecrets(c.Title, literals...)
		c.Message = scrubSecrets(c.Message, literals...)
		c.Fix = scrubSecrets(c.Fix, literals...)
		clean.Checks = append(clean.Checks, c)
	}
	message = strings.TrimSpace(scrubSecrets(message, literals...))
	if r := []rune(message); len(r) > maxHelpMessage {
		message = string(r[:maxHelpMessage])
	}
	return helpRequest{Message: message, DoctorReport: jsonReport{Creator: version.Get().Version, Report: clean}}
}

// errNotSignedIn means there is no saved sign-in, or the server no longer accepts it.
var errNotSignedIn = errors.New("not signed in")

// postHelpRequest sends req with the builder token and returns the server's answer.
func postHelpRequest(ctx context.Context, server, token string, req helpRequest) (helpCreated, error) {
	body, err := json.Marshal(req)
	if err != nil {
		return helpCreated{}, err
	}
	ctx, cancel := context.WithTimeout(ctx, sendTimeout)
	defer cancel()
	httpReq, err := http.NewRequestWithContext(ctx, http.MethodPost, strings.TrimRight(server, "/")+helpRequestPath, bytes.NewReader(body))
	if err != nil {
		return helpCreated{}, err
	}
	httpReq.Header.Set("Content-Type", "application/json")
	httpReq.Header.Set("Accept", "application/json")
	httpReq.Header.Set("Authorization", "Bearer "+token)
	httpReq.Header.Set("User-Agent", userAgent())
	resp, err := http.DefaultClient.Do(httpReq)
	if err != nil {
		return helpCreated{}, fmt.Errorf("can't reach PathCreators at %s: %w", server, err)
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(io.LimitReader(resp.Body, 1<<20))
	if resp.StatusCode == http.StatusUnauthorized {
		return helpCreated{}, errNotSignedIn
	}
	if resp.StatusCode != http.StatusCreated && resp.StatusCode != http.StatusOK {
		var problem struct {
			Detail struct {
				Message string `json:"message"`
			} `json:"detail"`
		}
		if json.Unmarshal(raw, &problem) == nil && problem.Detail.Message != "" {
			return helpCreated{}, errors.New(plain(problem.Detail.Message))
		}
		return helpCreated{}, fmt.Errorf("PathCreators answered %s", resp.Status)
	}
	var created helpCreated
	if err := json.Unmarshal(raw, &created); err != nil {
		return helpCreated{}, fmt.Errorf("PathCreators sent an answer Creator doesn't understand: %w", err)
	}
	return created, nil
}

// sendReport runs --send after the report was printed. It returns an exitError when the
// request couldn't be sent, after saying why in plain words.
func (o *sendOptions) sendReport(cmd *cobra.Command, rep framework.Report) error {
	out, errOut := cmd.OutOrStdout(), cmd.ErrOrStderr()
	acct, err := openAccount("")
	if err != nil {
		return err
	}
	cred, _, err := acct.vault.Load(acct.server)
	if errors.Is(err, keychain.ErrNotFound) || (err == nil && cred.Expired(nowFunc())) {
		fmt.Fprintln(errOut, "Your report wasn't sent: this computer isn't signed in to PathCreators.")
		fmt.Fprintln(errOut, "Run \"creator login\", then \"creator doctor --send\" again, or ask an organiser in the room.")
		return exitError{code: 1}
	}
	if err != nil {
		return err
	}
	created, err := postHelpRequest(cmd.Context(), acct.server, cred.Token, buildHelpRequest(rep, o.message, cred.Token))
	switch {
	case errors.Is(err, errNotSignedIn):
		fmt.Fprintln(errOut, "Your report wasn't sent: PathCreators doesn't accept this computer's sign-in any more.")
		fmt.Fprintln(errOut, "Run \"creator login\", then \"creator doctor --send\" again.")
		return exitError{code: 1}
	case err != nil:
		fmt.Fprintf(errOut, "Your report wasn't sent: %v\n", err)
		fmt.Fprintln(errOut, "Try again in a minute, or ask an organiser in the room.")
		return exitError{code: 1}
	}
	fmt.Fprintln(out)
	fmt.Fprintln(out, "Sent. Your event's organisers have your request and this report.")
	if created.Redactions > 0 {
		fmt.Fprintln(out, "Something that looked like a password or key was removed before it was kept.")
	}
	if created.TeamPageURL != "" {
		fmt.Fprintf(out, "Follow it on your team page: %s\n", plain(created.TeamPageURL))
	}
	return nil
}
