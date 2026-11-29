package launch

// What the builder reads: the banner (CRT-01), the status line (CRT-03) and the /team-status
// block, in the FaithTech voice (docs/brand/voice-and-copy.md): plain words, "time left
// tonight", "AI budget", one symbol per line, never colour alone, 80 columns, NO_COLOR.
// Attribution always reads "runs Claude Code" (ADR-009, CRT-07).

import (
	"fmt"
	"strings"
	"time"
)

// Attribution is the CRT-07 wording (ADR-009): Creator runs Claude Code; it is not "powered
// by", made by or endorsed by Anthropic.
const Attribution = "runs Claude Code"

// Duration says d the way the voice guide does: "2 h 50 m", "45 m", "under a minute".
func Duration(d time.Duration) string {
	if d < time.Minute {
		return "under a minute"
	}
	d = d.Truncate(time.Minute)
	days, h, m := int(d/(24*time.Hour)), int(d%(24*time.Hour)/time.Hour), int(d%time.Hour/time.Minute)
	switch {
	case days > 0:
		return fmt.Sprintf("%d d %d h", days, h)
	case h > 0:
		return fmt.Sprintf("%d h %d m", h, m)
	default:
		return fmt.Sprintf("%d m", m)
	}
}

// Style turns colour on or off (NO_COLOR, or output that isn't a terminal).
type Style struct{ Color bool }

func (s Style) wrap(code, text string) string {
	if !s.Color {
		return text
	}
	return "\x1b[" + code + "m" + text + "\x1b[0m"
}

// Yellow is Pathfinder yellow, for the banner frame only.
func (s Style) Yellow(t string) string { return s.wrap("1;38;5;220", t) }

// Dim is for the attribution line.
func (s Style) Dim(t string) string { return s.wrap("2", t) }

// timeLine is "2 h 50 m left tonight" (or when it opens, or that it has ended).
func timeLine(st *Status, now time.Time) string {
	state, left, opensIn := st.Window(now)
	switch state {
	case WindowNotOpen:
		return fmt.Sprintf("opens in %s", Duration(opensIn))
	case WindowClosed:
		return "event ended"
	default:
		return fmt.Sprintf("%s left", Duration(left))
	}
}

func budgetShort(st *Status) string {
	if st.AI.Status == "not_set_up" {
		return "AI budget not set up yet"
	}
	return fmt.Sprintf("AI budget %d%% used", st.AI.PercentUsed)
}

// Banner is the CRT-01 banner: team, event, time left and AI budget, a purpose prompt, and
// the attribution. FaithTech's own frame, nothing that looks like Claude Code's header.
func Banner(st *Status, now time.Time, style Style) string {
	const width = 60
	line := func(text string) string {
		pad := width - 4 - len([]rune(text))
		if pad < 0 {
			text = string([]rune(text)[:width-5]) + "…"
			pad = 0
		}
		return style.Yellow("│") + " " + text + strings.Repeat(" ", pad) + " " + style.Yellow("│")
	}
	title := "─ PathCreators · Creator "
	top := style.Yellow("╭" + title + strings.Repeat("─", width-2-len([]rune(title))) + "╮")
	foot := " " + Attribution + " ─"
	bottom := style.Yellow("╰"+strings.Repeat("─", width-2-len([]rune(foot)))) + style.Dim(foot) + style.Yellow("╯")
	var b strings.Builder
	b.WriteString(top + "\n")
	if st == nil {
		b.WriteString(line("FaithTech PathCreators") + "\n")
		b.WriteString(line("\"Thought → Build.\"  What are we making today?") + "\n")
	} else {
		b.WriteString(line(fmt.Sprintf("Team %s · %s", st.Team.Name, st.Event.Name)) + "\n")
		b.WriteString(line(fmt.Sprintf("%s · %s", timeLine(st, now), budgetShort(st))) + "\n")
		b.WriteString(line("\"Thought → Build.\"  What are we making today?") + "\n")
	}
	b.WriteString(bottom + "\n")
	return b.String()
}

// StatusLine is the one line under Claude Code's prompt (CRT-03): team · % budget · time
// left · last deploy and the app's address · attribution. old marks a status that couldn't
// be refreshed.
func StatusLine(res Result, now time.Time) string { return StatusLineIn(res, now, Style{}) }

// StatusLineIn is StatusLine with colour on the deploy part when style asks for it: green
// once live, yellow while going live, red when the last change didn't go live. The words and
// the symbol say the same without colour.
func StatusLineIn(res Result, now time.Time, style Style) string {
	st := res.Status
	if st == nil {
		why := "status unavailable"
		if res.Err != nil && res.Err.Kind == ErrKindSignedOut || res.Err != nil && res.Err.Kind == ErrKindNoSignIn {
			why = "not signed in: run creator login"
		}
		return fmt.Sprintf("PathCreators · %s · %s", why, Attribution)
	}
	parts := []string{"PathCreators", "Team " + st.Team.Name, budgetShort(st), timeLine(st, now)}
	if deploy := deployShort(st, style); deploy != "" {
		parts = append(parts, deploy)
	}
	if res.Err != nil {
		parts = append(parts, fmt.Sprintf("as of %s ago", Duration(res.Age)))
	}
	parts = append(parts, Attribution)
	return strings.Join(parts, " · ")
}

// deployShort is the last deploy and the app's address (E10.S4): "✓ app live: https://…".
func deployShort(st *Status, style Style) string {
	url := plainText(st.Deploy.AppURL)
	at := func(text string) string {
		if url == "" {
			return text
		}
		return text + ": " + url
	}
	switch st.Deploy.State {
	case "live":
		return style.wrap("32", at("✓ app live"))
	case "deploying":
		return style.wrap("33", at("going live…"))
	case "failed":
		if st.Deploy.LiveSHA == "" {
			return style.wrap("31", at("✕ first deploy didn't go live (nothing is live yet)"))
		}
		return style.wrap("31", at("✕ last change didn't go live (the one before is still up)"))
	default:
		if url != "" {
			return "not live yet: " + url
		}
		return ""
	}
}

// plainText drops control characters, so nothing from the server can move the cursor or
// recolour the line.
func plainText(s string) string {
	return strings.Map(func(r rune) rune {
		if r < 0x20 || r == 0x7f || (r >= 0x80 && r < 0xa0) {
			return -1
		}
		return r
	}, s)
}

// CommandBlock is what /team-status shows (CRT-04 "/status": team, AI budget, deploy, app).
func CommandBlock(res Result, now time.Time) string {
	st := res.Status
	if st == nil {
		msg := "Creator couldn't get your team's status from PathCreators."
		if res.Err != nil {
			msg = fmt.Sprintf("Creator couldn't get your team's status: %s.", res.Err.Message)
		}
		return msg + "\nNext step: run  creator doctor  in a terminal."
	}
	var b strings.Builder
	fmt.Fprintf(&b, "Team        %s\n", st.Team.Name)
	fmt.Fprintf(&b, "Event       %s\n", st.Event.Name)
	state, left, opensIn := st.Window(now)
	switch state {
	case WindowNotOpen:
		fmt.Fprintf(&b, "Time        tonight's build opens in %s\n", Duration(opensIn))
	case WindowClosed:
		fmt.Fprintf(&b, "Time        tonight's event has ended\n")
	default:
		fmt.Fprintf(&b, "Time left   %s tonight\n", Duration(left))
	}
	if st.AI.Status == "not_set_up" {
		fmt.Fprintf(&b, "AI budget   not set up yet\n")
	} else {
		fmt.Fprintf(&b, "AI budget   %d%% used\n", st.AI.PercentUsed)
	}
	if st.AI.Message != "" {
		fmt.Fprintf(&b, "            %s\n", st.AI.Message)
	}
	switch st.Deploy.State {
	case "live":
		fmt.Fprintf(&b, "Live app    %s (your latest change is live)\n", orDash(st.Deploy.AppURL))
	case "deploying":
		fmt.Fprintf(&b, "Live app    %s (your latest change is going live)\n", orDash(st.Deploy.AppURL))
	case "failed":
		if st.Deploy.LiveSHA == "" {
			fmt.Fprintf(&b, "Live app    %s (your first deploy didn't go live, so nothing is live yet)\n", orDash(st.Deploy.AppURL))
		} else {
			fmt.Fprintf(&b, "Live app    %s (your latest change didn't go live; the last good one is still up)\n", orDash(st.Deploy.AppURL))
		}
	default:
		if st.Deploy.AppURL != "" {
			fmt.Fprintf(&b, "Live app    %s (nothing live yet: push to main to put it live)\n", st.Deploy.AppURL)
		} else {
			fmt.Fprintf(&b, "Live app    not set up yet\n")
		}
	}
	if st.Repository != nil && st.Repository.URL != "" {
		fmt.Fprintf(&b, "Repository  %s\n", st.Repository.URL)
	}
	fmt.Fprintf(&b, "Team page   %s\n", st.TeamPageURL)
	if res.Err != nil {
		fmt.Fprintf(&b, "(These numbers are from %s ago: %s.)\n", Duration(res.Age), res.Err.Message)
	}
	return strings.TrimRight(b.String(), "\n")
}

func orDash(s string) string {
	if s == "" {
		return "-"
	}
	return s
}
