package launch

// Session metadata for support (CRT-09): when a Creator session started and stopped, the
// versions in use and the pre-flight outcomes. Never prompts, code, file names or anything a
// builder typed. It stays on this computer (the cache folder), is capped at the last
// maxSessionLog lines, is shown by "creator help-me" so a builder can choose to share it, and
// goes with "creator uninstall". See docs/engineering/creator.md, "Privacy".

import (
	"bufio"
	"bytes"
	"encoding/json"
	"os"
	"path/filepath"
	"time"
)

// SessionLogFile is the metadata log in the cache folder.
const SessionLogFile = "sessions.jsonl"

const maxSessionLog = 200

// SessionRecord is one line of the log. Its fields are the whole of what is recorded.
type SessionRecord struct {
	Event          string             `json:"event"` // "start" or "stop"
	At             time.Time          `json:"at"`
	CreatorVersion string             `json:"creator_version,omitempty"`
	PluginVersion  string             `json:"plugin_version,omitempty"`
	Preflight      map[string]Outcome `json:"preflight,omitempty"`
	Reason         string             `json:"reason,omitempty"` // why a session stopped (Claude Code's SessionEnd reason)
}

// StartRecord is the "start" line for a pre-flight.
func StartRecord(p *Plan, version string, now time.Time) SessionRecord {
	r := SessionRecord{Event: "start", At: now.UTC(), CreatorVersion: version, PluginVersion: p.Plugin, Preflight: map[string]Outcome{}}
	for _, c := range p.Checks {
		r.Preflight[c.ID] = c.Outcome
	}
	return r
}

// AppendSession adds r to the log, keeping the last maxSessionLog lines.
func AppendSession(cacheDir string, r SessionRecord) error {
	line, err := json.Marshal(r)
	if err != nil {
		return err
	}
	lines := ReadSessions(cacheDir, maxSessionLog-1)
	var buf bytes.Buffer
	for _, l := range lines {
		b, _ := json.Marshal(l)
		buf.Write(append(b, '\n'))
	}
	buf.Write(append(line, '\n'))
	if err := os.MkdirAll(cacheDir, 0o700); err != nil {
		return err
	}
	return writeAtomic(filepath.Join(cacheDir, SessionLogFile), buf.Bytes(), 0o600)
}

// ReadSessions returns the last n records (fewer if there aren't that many).
func ReadSessions(cacheDir string, n int) []SessionRecord {
	data, err := os.ReadFile(filepath.Join(cacheDir, SessionLogFile))
	if err != nil {
		return nil
	}
	var out []SessionRecord
	sc := bufio.NewScanner(bytes.NewReader(data))
	for sc.Scan() {
		var r SessionRecord
		if json.Unmarshal(sc.Bytes(), &r) == nil && r.Event != "" {
			out = append(out, r)
		}
	}
	if len(out) > n {
		out = out[len(out)-n:]
	}
	return out
}
