package cmd

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"strings"

	"github.com/estephanbe/pathcreators/cli/internal/keychain"
	"github.com/spf13/cobra"
)

func init() { register(newStatusCmd) }

// aiUsage is the answer of GET /api/ai-usage/me (E06.S3, GW-09).
type aiUsage struct {
	TeamName          string  `json:"team_name"`
	Status            string  `json:"status"`
	PercentUsed       int     `json:"percent_used"`
	Limiting          string  `json:"limiting"`
	BudgetPercentUsed int     `json:"budget_percent_used"`
	UsedUSD           float64 `json:"used_usd"`
	BudgetUSD         float64 `json:"budget_usd"`
	SpendCapUSD       int     `json:"spend_cap_usd"`
	TokensUsed        int64   `json:"tokens_used"`
	TokensLimit       int64   `json:"tokens_limit"`
	RequestsUsed      int64   `json:"requests_used"`
	RequestsLimit     int64   `json:"requests_limit"`
	RatePerMinute     int     `json:"rate_per_minute"`
	Message           string  `json:"message"`
}

const usagePath = "/api/ai-usage/me"
const maxUsageBody = 64 << 10

var errStatusSignedOut = errors.New("signed out")

func newStatusCmd() *cobra.Command {
	var server string
	var asJSON bool
	cmd := &cobra.Command{
		Use:   "status",
		Short: "Show how much of your team's AI budget is used",
		Long: `Show how much of your team's AI budget your team has used so far.

The budget is shared by everyone on your team. When it runs out, AI pauses for
the whole team until an organiser adds more. The numbers are a few seconds
behind what you just did.`,
		Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, _ []string) error {
			out, errOut := cmd.OutOrStdout(), cmd.ErrOrStderr()
			acct, err := openAccount(server)
			if err != nil {
				return err
			}
			cred, _, err := acct.vault.Load(acct.server)
			if errors.Is(err, keychain.ErrNotFound) {
				fmt.Fprintf(errOut, "This computer isn't signed in to PathCreators (%s).\nRun: creator login\n", acct.server)
				return exitError{code: 1}
			}
			if err != nil {
				return err
			}
			raw, usage, err := fetchUsage(cmd, acct, cred.Token)
			switch {
			case errors.Is(err, errStatusSignedOut):
				fmt.Fprintln(errOut, "Your sign-in isn't valid any more (it expired, or your team changed).")
				fmt.Fprintln(errOut, "Run: creator login")
				return exitError{code: 1}
			case err != nil:
				fmt.Fprintf(errOut, "Couldn't get your team's AI budget from PathCreators (%v).\n", err)
				fmt.Fprintln(errOut, "Check your internet connection and try again in a minute.")
				return exitError{code: 1}
			}
			if asJSON {
				_, err := out.Write(append(raw, '\n'))
				return err
			}
			printUsage(out, usage)
			return nil
		},
	}
	cmd.Flags().StringVar(&server, "server", "", "the PathCreators address, if not the usual one")
	cmd.Flags().BoolVar(&asJSON, "json", false, "print the details as JSON, for other programs to read")
	return cmd
}

func fetchUsage(cmd *cobra.Command, acct account, token string) ([]byte, aiUsage, error) {
	var usage aiUsage
	req, err := http.NewRequestWithContext(cmd.Context(), http.MethodGet, acct.client.Server+usagePath, nil)
	if err != nil {
		return nil, usage, err
	}
	req.Header.Set("Authorization", "Bearer "+token)
	req.Header.Set("Accept", "application/json")
	req.Header.Set("User-Agent", acct.client.UserAgent)
	resp, err := acct.client.HTTP.Do(req)
	if err != nil {
		return nil, usage, fmt.Errorf("can't reach %s", acct.server)
	}
	defer resp.Body.Close()
	body, err := io.ReadAll(io.LimitReader(resp.Body, maxUsageBody))
	if err != nil {
		return nil, usage, err
	}
	if resp.StatusCode == http.StatusUnauthorized {
		return nil, usage, errStatusSignedOut
	}
	if resp.StatusCode != http.StatusOK {
		return nil, usage, fmt.Errorf("PathCreators answered %s", resp.Status)
	}
	if err := json.Unmarshal(body, &usage); err != nil {
		return nil, usage, errors.New("PathCreators sent an answer Creator doesn't understand")
	}
	return body, usage, nil
}

// bar draws percent (0-100) as a 20-cell bar, in plain characters any terminal shows.
func bar(percent int) string {
	percent = max(0, min(100, percent))
	full := percent / 5
	return "[" + strings.Repeat("#", full) + strings.Repeat(".", 20-full) + "]"
}

// money shows dollars with cents, or with four decimals when the budget is under a dollar
// (a tiny test budget would otherwise read "$0.01 of $0.01").
func money(v, budget float64) string {
	if budget < 1 {
		return fmt.Sprintf("$%.4f", v)
	}
	return fmt.Sprintf("$%.2f", v)
}

func printUsage(w io.Writer, u aiUsage) {
	fmt.Fprintf(w, "Team        %s\n", plain(u.TeamName))
	if u.Status == "not_set_up" {
		fmt.Fprintf(w, "AI budget   not set up yet\n\n%s\n", plain(u.Message))
		return
	}
	fmt.Fprintf(w, "AI budget   %s %3d%% used  (%s of %s)\n", bar(u.BudgetPercentUsed), u.BudgetPercentUsed, money(u.UsedUSD, u.BudgetUSD), money(u.BudgetUSD, u.BudgetUSD))
	fmt.Fprintf(w, "Tokens      %d of %d\n", u.TokensUsed, u.TokensLimit)
	fmt.Fprintf(w, "Requests    %d of %d\n", u.RequestsUsed, u.RequestsLimit)
	fmt.Fprintf(w, "\n%s\n", plain(u.Message))
	if u.Status == "reached" {
		fmt.Fprintln(w, "Your code is safe in your team repo.")
	}
}
