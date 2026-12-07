package steps

// Shared by the Claude Code steps (claude_install.go, claude_settings.go): where things live
// on this computer, how commands run, run options, the record of what setup changed, and a
// JSON object that keeps the builder's key order.
//
// The record (setup-state.json in Creator's folder) is one entry per step ID. It is what
// makes the steps reversible, and it tells E06.S5's sign-out / uninstall / repair exactly
// what PathCreators changed. New steps add their own entry; nothing here changes for them.

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"strings"
	"time"

	"github.com/estephanbe/pathcreators/cli/internal/config"
)

// Options are the "creator setup" flags the steps care about. The setup command sets them
// with Configure before running.
type Options struct {
	// InstallClaudeCode allows running Anthropic's official Claude Code installer
	// (--install-claude-code). Without it, setup only shows how to install it.
	InstallClaudeCode bool
	// Out receives notes the steps print while they work (what they ran, what they left).
	Out io.Writer
	// SignIn runs "creator login" (the sign-in step uses it; nil means sign-in can't run here).
	SignIn func(ctx context.Context) error
	// RemoveClaudeCode lets "creator uninstall --remove-claude-code" remove Claude Code too.
	RemoveClaudeCode bool
}

var options = Options{Out: io.Discard}

// Configure sets the options for the next run.
func Configure(o Options) {
	if o.Out == nil {
		o.Out = io.Discard
	}
	options = o
}

// machine is what the Claude Code steps need to know about this computer. Tests build one
// pointing at t.TempDir(); real runs use thisMachine().
type machine struct {
	home       string // the user's home folder
	claudeDir  string // Claude Code's settings folder: $CLAUDE_CONFIG_DIR, or ~/.claude
	creatorDir string // Creator's own folder (config.Dir())
	goos       string // runtime.GOOS (tests pin it)
	lookPath   func(name string) (string, error)
	run        func(ctx context.Context, name string, args ...string) ([]byte, error)
	executable func() (string, error) // where this creator binary is (os.Executable)
	getenv     func(string) string
	tempDir    string // os.TempDir(): a creator there is a temporary copy
}

func thisMachine() (machine, error) {
	home, err := os.UserHomeDir()
	if err != nil {
		return machine{}, fmt.Errorf("can't find your home folder: %w", err)
	}
	creatorDir, err := config.Dir()
	if err != nil {
		return machine{}, err
	}
	claudeDir := os.Getenv("CLAUDE_CONFIG_DIR")
	if claudeDir == "" {
		claudeDir = filepath.Join(home, ".claude")
	}
	return machine{
		home:       home,
		claudeDir:  claudeDir,
		creatorDir: creatorDir,
		goos:       runtime.GOOS,
		lookPath:   exec.LookPath,
		run:        runCommand,
		executable: os.Executable,
		getenv:     os.Getenv,
		tempDir:    os.TempDir(),
	}, nil
}

func runCommand(ctx context.Context, name string, args ...string) ([]byte, error) {
	ctx, cancel := context.WithTimeout(ctx, 10*time.Minute)
	defer cancel()
	return exec.CommandContext(ctx, name, args...).CombinedOutput()
}

func note(format string, args ...any) {
	fmt.Fprintf(options.Out, "      "+format+"\n", args...)
}

// --- the record of what setup changed ----------------------------------------------------

const stateFile = "setup-state.json"

func loadRecords(dir string) (map[string]json.RawMessage, error) {
	records := map[string]json.RawMessage{}
	data, err := os.ReadFile(filepath.Join(dir, stateFile))
	if errors.Is(err, fs.ErrNotExist) {
		return records, nil
	}
	if err != nil {
		return nil, err
	}
	if err := json.Unmarshal(data, &records); err != nil || records == nil {
		return nil, fmt.Errorf("%s is damaged; run: creator setup --repair", filepath.Join(dir, stateFile))
	}
	return records, nil
}

// RecoverState is "creator setup --repair" for Creator's own record: a damaged
// setup-state.json is moved aside (to setup-state.json.damaged-<time>, never over an earlier
// one) so setup can start a new one.
// The steps then recognise their own values without it (see claudeSettings.Apply). It returns
// a line for the builder when it moved something, or "".
func RecoverState() (string, error) {
	dir, err := config.Dir()
	if err != nil {
		return "", err
	}
	return recoverState(dir)
}

func recoverState(dir string) (string, error) {
	path := filepath.Join(dir, stateFile)
	data, err := os.ReadFile(path)
	if errors.Is(err, fs.ErrNotExist) {
		return "", nil
	}
	if err != nil {
		return "", err // unreadable for another reason (permissions): say so, don't guess
	}
	var records map[string]json.RawMessage
	if json.Unmarshal(data, &records) == nil && records != nil {
		return "", nil
	}
	aside := damagedName(path, time.Now())
	if err := os.Rename(path, aside); err != nil {
		return "", err
	}
	return fmt.Sprintf("Setup's record (%s) was damaged; it was moved to %s and a new one will be written.", path, aside), nil
}

// damagedName is a name next to path that no earlier repair used:
// setup-state.json.damaged-20261129T100403Z, with -2, -3... if that is taken.
func damagedName(path string, now time.Time) string {
	base := path + ".damaged-" + now.UTC().Format("20060102T150405Z")
	name := base
	for i := 2; ; i++ {
		if _, err := os.Lstat(name); errors.Is(err, fs.ErrNotExist) {
			return name
		}
		name = fmt.Sprintf("%s-%d", base, i)
	}
}

// loadRecord reads step id's entry into v. It reports whether there was one.
func loadRecord(dir, id string, v any) (bool, error) {
	records, err := loadRecords(dir)
	if err != nil {
		return false, err
	}
	raw, ok := records[id]
	if !ok {
		return false, nil
	}
	return true, json.Unmarshal(raw, v)
}

// saveRecord stores step id's entry (v == nil removes it; no entries left removes the file).
func saveRecord(dir, id string, v any) error {
	records, err := loadRecords(dir)
	if err != nil {
		return err
	}
	if v == nil {
		delete(records, id)
	} else {
		raw, err := json.Marshal(v)
		if err != nil {
			return err
		}
		records[id] = raw
	}
	path := filepath.Join(dir, stateFile)
	if len(records) == 0 {
		if err := os.Remove(path); err != nil && !errors.Is(err, fs.ErrNotExist) {
			return err
		}
		return nil
	}
	if err := config.PrivateDir(dir); err != nil {
		return err
	}
	data, err := json.MarshalIndent(records, "", "  ")
	if err != nil {
		return err
	}
	return writeFileAtomic(path, append(data, '\n'), 0o600)
}

// --- files -------------------------------------------------------------------------------

// resolveLink follows a symlinked file (a dotfiles manager's link, say) to the real file,
// so it is the target that gets rewritten and the link stays a link.
func resolveLink(path string) (string, error) {
	info, err := os.Lstat(path)
	if err != nil || info.Mode()&os.ModeSymlink == 0 {
		return path, nil // not there yet, or a plain file: write it as is
	}
	target, err := filepath.EvalSymlinks(path)
	if err != nil {
		return "", fmt.Errorf("%s is a link to a file that doesn't exist (%v); fix the link, then run setup again", path, err)
	}
	return target, nil
}

// writeFileAtomic writes a temporary file in the same folder, syncs it to disk, then
// renames it over path, so a crash never leaves half a file. An existing file keeps its
// permissions. A symlinked path is resolved first (resolveLink).
func writeFileAtomic(path string, data []byte, mode os.FileMode) error {
	path, err := resolveLink(path)
	if err != nil {
		return err
	}
	if info, err := os.Stat(path); err == nil {
		mode = info.Mode().Perm()
	}
	tmp, err := os.CreateTemp(filepath.Dir(path), "."+filepath.Base(path)+".*")
	if err != nil {
		return err
	}
	defer os.Remove(tmp.Name()) // no-op after the rename
	if _, err := tmp.Write(data); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Chmod(mode); err != nil && runtime.GOOS != "windows" {
		tmp.Close()
		return err
	}
	if err := tmp.Sync(); err != nil {
		tmp.Close()
		return err
	}
	if err := tmp.Close(); err != nil {
		return err
	}
	return os.Rename(tmp.Name(), path)
}

// quoteArg quotes a path for the shell Claude Code runs apiKeyHelper in: plain if safe,
// otherwise single-quoted (sh) or double-quoted (Windows cmd).
func quoteArg(s, goos string) string {
	if s != "" && !strings.ContainsAny(s, " \t\"'$`\\&|;<>()*?[]{}!#~%^") {
		return s
	}
	if goos == "windows" {
		return `"` + s + `"`
	}
	return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'"
}

// --- a JSON object that keeps its key order ------------------------------------------------

// object is a JSON object whose keys keep the order they were read in, with every value
// kept exactly as written. Rewriting a builder's settings file changes only what setup
// sets: no reordering, no re-escaping of "&", "<" or ">".
type object struct {
	keys   []string
	values map[string]json.RawMessage
}

func newObject() *object { return &object{values: map[string]json.RawMessage{}} }

// parseObject reads a JSON object; "null" or empty input is an empty object.
func parseObject(data []byte) (*object, error) {
	o := newObject()
	data = bytes.TrimSpace(data)
	if len(data) == 0 || string(data) == "null" {
		return o, nil
	}
	dec := json.NewDecoder(bytes.NewReader(data))
	tok, err := dec.Token()
	if err != nil {
		return nil, err
	}
	if delim, ok := tok.(json.Delim); !ok || delim != '{' {
		return nil, errors.New("expected an object")
	}
	for dec.More() {
		tok, err := dec.Token()
		if err != nil {
			return nil, err
		}
		key, _ := tok.(string)
		var value json.RawMessage
		if err := dec.Decode(&value); err != nil {
			return nil, err
		}
		o.set(key, value)
	}
	if _, err := dec.Token(); err != nil {
		return nil, err
	}
	if dec.More() {
		return nil, errors.New("unexpected data after the object")
	}
	return o, nil
}

func (o *object) get(key string) (json.RawMessage, bool) {
	v, ok := o.values[key]
	return v, ok
}

func (o *object) set(key string, value json.RawMessage) {
	if _, ok := o.values[key]; !ok {
		o.keys = append(o.keys, key)
	}
	o.values[key] = value
}

func (o *object) remove(key string) {
	if _, ok := o.values[key]; !ok {
		return
	}
	delete(o.values, key)
	for i, k := range o.keys {
		if k == key {
			o.keys = append(o.keys[:i], o.keys[i+1:]...)
			break
		}
	}
}

func (o *object) len() int { return len(o.keys) }

func (o *object) clone() *object {
	c := newObject()
	for _, k := range o.keys {
		c.set(k, o.values[k])
	}
	return c
}

// compact is the object as compact JSON, keys in order, values as they were.
func (o *object) compact() []byte {
	var buf bytes.Buffer
	buf.WriteByte('{')
	for i, k := range o.keys {
		if i > 0 {
			buf.WriteByte(',')
		}
		buf.Write(encode(k))
		buf.WriteByte(':')
		buf.Write(o.values[k])
	}
	buf.WriteByte('}')
	return buf.Bytes()
}

// pretty is the object indented with two spaces (json.Indent keeps order and escapes).
func (o *object) pretty() ([]byte, error) {
	var buf bytes.Buffer
	if err := json.Indent(&buf, o.compact(), "", "  "); err != nil {
		return nil, err
	}
	buf.WriteByte('\n')
	return buf.Bytes(), nil
}

// encode is json.Marshal without HTML escaping ("&", "<", ">" stay as they are).
func encode(v any) []byte {
	var buf bytes.Buffer
	enc := json.NewEncoder(&buf)
	enc.SetEscapeHTML(false)
	_ = enc.Encode(v)
	return bytes.TrimRight(buf.Bytes(), "\n")
}

func jsonEqual(a, b json.RawMessage) bool {
	var x, y any
	if json.Unmarshal(a, &x) != nil || json.Unmarshal(b, &y) != nil {
		return false
	}
	return bytes.Equal(encode(x), encode(y))
}
