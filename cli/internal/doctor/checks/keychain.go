package checks

import (
	"context"
	"fmt"
	"os"
	"runtime"
	"unicode"

	"github.com/estephanbe/pathcreators/cli/internal/config"
	"github.com/estephanbe/pathcreators/cli/internal/doctor/framework"
	"github.com/estephanbe/pathcreators/cli/internal/keychain"
)

func init() {
	framework.Register(keychainCheck{
		goos: runtime.GOOS,
		store: func() (*keychain.Store, error) {
			dir, err := config.Dir()
			if err != nil {
				return nil, err
			}
			return keychain.New(dir, runtime.GOOS), nil
		},
	})
}

// keychainCheck reports where Creator can keep the sign-in: the OS keychain, or the file
// fallback (readable only by you). It only asks the keychain for an entry that never exists,
// so it changes nothing.
type keychainCheck struct {
	goos  string
	store func() (*keychain.Store, error)
}

func (keychainCheck) ID() string    { return "keychain" }
func (keychainCheck) Title() string { return "Keychain" }
func (keychainCheck) Order() int    { return 60 }

func (c keychainCheck) Run(context.Context) framework.Result {
	store, err := c.store()
	if err != nil {
		return framework.Result{Status: framework.Fail, Message: fmt.Sprintf("Creator can't find its settings folder: %v", err), Fix: "Tell an organiser and attach: creator doctor --json"}
	}
	if res, bad := c.filePermissions(store); bad {
		return res
	}
	name := keychain.KeychainName(c.goos)
	if store.Mode() == string(keychain.KindFile) {
		return framework.Result{Status: framework.OK, Message: fmt.Sprintf("Set to keep your sign-in in a file only you can read (%s=file).", keychain.EnvStore)}
	}
	err = store.Probe()
	switch {
	case err == nil:
		return framework.Result{Status: framework.OK, Message: fmt.Sprintf("%s works; your sign-in is kept there.", upperFirst(name))}
	case store.Mode() == string(keychain.KindKeychain):
		return framework.Result{
			Status:  framework.Fail,
			Message: fmt.Sprintf("%s doesn't answer (%v), and %s=keychain forbids the file fallback.", upperFirst(name), err, keychain.EnvStore),
			Fix:     fmt.Sprintf("Unlock or start your keyring, or unset %s so Creator can use a private file.", keychain.EnvStore),
		}
	}
	return framework.Result{
		Status:  framework.OK,
		Message: fmt.Sprintf("This computer has no keychain Creator can use (%v), so your sign-in is kept in %s, readable only by you.", err, store.FilePath()),
	}
}

// filePermissions fails when the credentials file exists but others could read it.
func (c keychainCheck) filePermissions(store *keychain.Store) (framework.Result, bool) {
	if c.goos == "windows" {
		return framework.Result{}, false
	}
	info, err := os.Stat(store.FilePath())
	if err != nil || info.Mode().Perm()&0o077 == 0 {
		return framework.Result{}, false
	}
	return framework.Result{
		Status:  framework.Fail,
		Message: fmt.Sprintf("Your sign-in file %s can be read by other people on this computer (permissions %v).", store.FilePath(), info.Mode().Perm()),
		Fix:     fmt.Sprintf("Run: chmod 600 %q, then creator logout and creator login to get a new sign-in.", store.FilePath()),
	}, true
}

func upperFirst(s string) string {
	r := []rune(s)
	if len(r) > 0 {
		r[0] = unicode.ToUpper(r[0])
	}
	return string(r)
}
