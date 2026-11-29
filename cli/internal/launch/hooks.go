package launch

// The FaithTech plugin's session hooks (CRT-05) call "creator hook <event>", so they work the
// same in a Creator session and in plain "claude", on every OS, and read the team's status
// from the shared cache (at most one request a minute):
//
//   - session-start: the welcome and the purpose reminder, adjusted to the builder's skill
//     level from the intake, as context for Claude, and a one-line welcome for the builder;
//   - prompt: now and then, a gentle purpose reminder; once each, a heads-up at 30 and 10
//     minutes left and when the AI budget is nearly used;
//   - session-end: the stop time for the session log (CRT-09).
//
// A hook never blocks Claude Code: on any problem it prints nothing and exits 0. And it stays
// silent (no context, no reminders) unless InScope: a live team status, the event window open,
// and the session's folder inside the team repository's clone. Plain "claude" in any other
// project is left alone.

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// HookInput is the part of Claude Code's hook input Creator reads. The prompt itself is never
// read or stored.
type HookInput struct {
	SessionID string `json:"session_id"`
	Cwd       string `json:"cwd"`    // the session's folder
	Source    string `json:"source"` // SessionStart: startup, resume, clear, compact
	Reason    string `json:"reason"` // SessionEnd
}

// ReadHookInput reads the hook's JSON from stdin, ignoring everything but HookInput.
func ReadHookInput(r io.Reader) HookInput {
	var in HookInput
	_ = json.NewDecoder(io.LimitReader(r, 1<<20)).Decode(&in)
	return in
}

type hookOutput struct {
	SystemMessage string `json:"systemMessage,omitempty"`
	Specific      struct {
		Event   string `json:"hookEventName"`
		Context string `json:"additionalContext"`
	} `json:"hookSpecificOutput"`
}

func emit(w io.Writer, event, context, message string) {
	var out hookOutput
	out.SystemMessage = message
	out.Specific.Event, out.Specific.Context = event, context
	_ = json.NewEncoder(w).Encode(out)
}

// InScope reports whether the hooks may add anything: the status is live (fetched within the
// minute without error), the event window is open, and in.Cwd is inside a clone of the team
// repository (git, bounded, never prompting).
func InScope(ctx context.Context, in HookInput, res Result, now time.Time, git func(ctx context.Context, dir string, args ...string) (string, error)) bool {
	st := res.Status
	if st == nil || res.Err != nil || st.Repository == nil || in.Cwd == "" || git == nil {
		return false
	}
	if state, _, _ := st.Window(now); state != WindowOpen {
		return false
	}
	top, err := git(ctx, in.Cwd, "rev-parse", "--show-toplevel")
	if err != nil {
		return false
	}
	remote, err := git(ctx, strings.TrimSpace(top), "remote", "get-url", "origin")
	return err == nil && remoteIs(strings.TrimSpace(remote), st.Repository.FullName, st.Repository.Name)
}

func levelGuidance(level string) string {
	switch level {
	case "never_built":
		return "They have never built software before: explain every step in plain words, with no jargon, and check they are following."
	case "some_experience":
		return "They have some experience: explain new ideas briefly, without over-explaining the basics."
	case "experienced":
		return "They are an experienced builder: keep it short and skip explanations unless they ask, but keep the purpose in view."
	default:
		return "You don't know their experience yet: start in plain words and adjust to how they answer."
	}
}

// skillHint names the FaithTech build guide skill (E09.S1), so Claude loads it from the first
// turn even when the builder's first words (an answer to the welcome) match none of the
// skill's trigger phrases (E09.S2 dry runs, finding F01).
const skillHint = " To guide them from their idea to a live app, step by step, use the faithtech skill (faithtech:faithtech), the FaithTech build guide."

// SessionStart writes the welcome and purpose reminder (CRT-05).
func SessionStart(w io.Writer, in HookInput, res Result, now time.Time) {
	st := res.Status
	if st == nil {
		emit(w, "SessionStart",
			"FaithTech PathCreators session. Welcome the builder warmly in one or two short sentences. Before any code, ask who this is for and why it matters to them. Mention once that /team-status shows their AI budget and time left, and /help-me reaches a person on the event team."+skillHint,
			"Welcome to PathCreators. Who is this for, and why does it matter to them?")
		return
	}
	first := firstName(st.BuilderName)
	state, left, _ := st.Window(now)
	timeText := Duration(left) + " left tonight"
	if state != WindowOpen {
		timeText = map[string]string{WindowNotOpen: "the build window hasn't opened yet", WindowClosed: "tonight's event has ended"}[state]
	}
	var b strings.Builder
	fmt.Fprintf(&b, "FaithTech PathCreators session. The builder is %s, on team %s at %s. %s; the team has used %d%% of its AI budget.",
		first, st.Team.Name, st.Event.Name, capitalise(timeText), st.AI.PercentUsed)
	if st.ProjectSummary != "" {
		fmt.Fprintf(&b, " The team's project, in their words: %q.", st.ProjectSummary)
	}
	if in.Source == "resume" || in.Source == "compact" || in.Source == "clear" {
		b.WriteString(" The session is continuing: don't repeat a full welcome; if it helps, remind them in one line of who the app is for.")
	} else {
		fmt.Fprintf(&b, " Start by welcoming %s warmly by first name in one or two short sentences. Then remind them of their purpose: ask who this is for and why it matters to them", first)
		if st.ProjectSummary != "" {
			b.WriteString(" (reflect their project back and ask whether that still holds)")
		}
		b.WriteString(". Mention once that /team-status shows their AI budget and time left, and /help-me reaches a person on the event team.")
	}
	b.WriteString(" " + levelGuidance(st.SkillLevel))
	b.WriteString(skillHint)
	msg := fmt.Sprintf("Welcome, %s. Team %s · %s · AI budget %d%% used. Who is this for, and why does it matter?", first, st.Team.Name, timeText, st.AI.PercentUsed)
	if in.Source != "" && in.Source != "startup" {
		msg = ""
	}
	emit(w, "SessionStart", b.String(), msg)
}

func capitalise(s string) string {
	if s == "" {
		return s
	}
	return strings.ToUpper(s[:1]) + s[1:]
}

// --- reminders while building ---------------------------------------------------------------

// HookStateFile keeps, per session, how many prompts there were and which reminders were given.
const HookStateFile = "hook-state.json"

// Reminder rhythm.
const (
	PurposeEveryPrompts = 8
	PurposeEvery        = 45 * time.Minute
)

type sessionState struct {
	Prompts     int       `json:"prompts"`
	LastPurpose time.Time `json:"last_purpose"`
	Warned30    bool      `json:"warned_30,omitempty"`
	Warned10    bool      `json:"warned_10,omitempty"`
	WarnedQuota bool      `json:"warned_quota,omitempty"`
	Seen        time.Time `json:"seen"`
}

// Prompt adds the reminders that are due, if any (CRT-05). The state file is read and written
// under a lock, so two sessions prompting at once don't lose each other's counts; if the lock
// can't be had quickly, this prompt gets no reminder.
func Prompt(w io.Writer, cacheDir string, in HookInput, res Result, now time.Time) {
	if os.MkdirAll(cacheDir, 0o700) != nil {
		return
	}
	unlock, ok := waitLock(filepath.Join(cacheDir, hookLockFile), time.Second)
	if !ok {
		return
	}
	defer unlock()
	states := map[string]*sessionState{}
	path := filepath.Join(cacheDir, HookStateFile)
	if data, err := os.ReadFile(path); err == nil {
		_ = json.Unmarshal(data, &states)
	}
	for id, s := range states {
		if s == nil || now.Sub(s.Seen) > 48*time.Hour {
			delete(states, id)
		}
	}
	id := in.SessionID
	if id == "" {
		id = "unknown"
	}
	s := states[id]
	if s == nil {
		s = &sessionState{LastPurpose: now} // the welcome just asked about purpose
		states[id] = s
	}
	s.Prompts++
	s.Seen = now
	var notes []string
	if s.Prompts%PurposeEveryPrompts == 0 || now.Sub(s.LastPurpose) >= PurposeEvery {
		s.LastPurpose = now
		note := "Purpose reminder: when it fits naturally in your reply, connect the work to the people this app is for (who is this for, and why does it matter to them?), in one short line."
		if res.Status != nil && res.Status.ProjectSummary != "" {
			note += fmt.Sprintf(" Their project: %q.", res.Status.ProjectSummary)
		}
		notes = append(notes, note)
	}
	if st := res.Status; st != nil {
		if state, left, _ := st.Window(now); state == WindowOpen {
			switch {
			case left <= 10*time.Minute && !s.Warned10:
				s.Warned10, s.Warned30 = true, true
				notes = append(notes, fmt.Sprintf("Time: only %s left tonight. Tell the builder kindly at the start of your reply, and help them commit and push their work now so it's saved.", Duration(left)))
			case left <= 30*time.Minute && !s.Warned30:
				s.Warned30 = true
				notes = append(notes, fmt.Sprintf("Time: %s left tonight. Mention it gently, and suggest committing and pushing their work soon so it's saved.", Duration(left)))
			}
		}
		if st.AI.Status == "near_limit" && !s.WarnedQuota {
			s.WarnedQuota = true
			notes = append(notes, "AI budget: "+st.AI.Message+" Mention it once, kindly, and keep replies focused.")
		}
	}
	if data, err := json.Marshal(states); err == nil {
		_ = writeAtomic(path, data, 0o600)
	}
	if len(notes) > 0 {
		emit(w, "UserPromptSubmit", strings.Join(notes, " "), "")
	}
}

const hookLockFile = "hook-state.lock"

// waitLock takes an exclusive lock file, waiting up to wait for another process to let go. A
// lock older than lockStale belongs to a process that died and is taken over.
func waitLock(path string, wait time.Duration) (unlock func(), ok bool) {
	deadline := time.Now().Add(wait)
	for {
		f, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o600)
		if err == nil {
			f.Close()
			return func() { os.Remove(path) }, true
		}
		if !errors.Is(err, fs.ErrExist) {
			return nil, false
		}
		if info, err := os.Stat(path); err == nil && time.Since(info.ModTime()) > lockStale {
			os.Remove(path)
			continue
		}
		if time.Now().After(deadline) {
			return nil, false
		}
		time.Sleep(20 * time.Millisecond)
	}
}
