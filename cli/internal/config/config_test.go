package config

import (
	"os"
	"path/filepath"
	"runtime"
	"strings"
	"testing"
)

func TestNormaliseServer(t *testing.T) {
	good := map[string]string{
		"https://pathcreators.example.org/": "https://pathcreators.example.org",
		" https://pc.example.org/base ":     "https://pc.example.org/base",
		"http://127.0.0.1:58173":            "http://127.0.0.1:58173",
		"http://localhost:5173/":            "http://localhost:5173",
	}
	for in, want := range good {
		got, err := NormaliseServer(in)
		if err != nil || got != want {
			t.Errorf("NormaliseServer(%q) = %q, %v; want %q", in, got, err, want)
		}
	}
	for _, bad := range []string{"", "pathcreators.example.org", "ftp://x.org", "http://pathcreators.example.org", "https://user:pw@x.org", "https://x.org/?a=1", "file:///etc/passwd"} {
		if _, err := NormaliseServer(bad); err == nil {
			t.Errorf("NormaliseServer(%q) should fail", bad)
		}
	}
}

func TestServerPrecedence(t *testing.T) {
	dir := t.TempDir()
	t.Setenv(EnvServer, "")
	saved := DefaultServer
	t.Cleanup(func() { DefaultServer = saved })
	DefaultServer = "https://default.example.org"

	if got, _ := Server("", dir); got != "https://default.example.org" {
		t.Fatalf("default: %q", got)
	}
	if err := Save(dir, Settings{Server: "https://saved.example.org"}); err != nil {
		t.Fatal(err)
	}
	if info, _ := os.Stat(filepath.Join(dir, FileName)); info.Mode().Perm()&0o077 != 0 && !strings.Contains(os.Getenv("OS"), "Windows") {
		t.Errorf("config.json should be private, mode %v", info.Mode().Perm())
	}
	if got, _ := Server("", dir); got != "https://saved.example.org" {
		t.Fatalf("saved: %q", got)
	}
	t.Setenv(EnvServer, "https://env.example.org")
	if got, _ := Server("", dir); got != "https://env.example.org" {
		t.Fatalf("env: %q", got)
	}
	if got, _ := Server("https://flag.example.org/", dir); got != "https://flag.example.org" {
		t.Fatalf("flag: %q", got)
	}
	if _, err := Server("http://evil.example.org", dir); err == nil {
		t.Fatal("plain http to another computer must be refused")
	}
}

func TestDamagedConfig(t *testing.T) {
	dir := t.TempDir()
	if err := os.WriteFile(filepath.Join(dir, FileName), []byte("{"), 0o600); err != nil {
		t.Fatal(err)
	}
	if _, err := Load(dir); err == nil || !strings.Contains(err.Error(), "damaged") {
		t.Fatalf("Load err = %v", err)
	}
}

func TestPrivateDirTightensAnExistingFolder(t *testing.T) {
	if runtime.GOOS == "windows" {
		t.Skip("ACLs, not modes")
	}
	dir := filepath.Join(t.TempDir(), "pathcreators")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := Save(dir, Settings{Server: "https://pc.example.org"}); err != nil {
		t.Fatal(err)
	}
	info, _ := os.Stat(dir)
	if info.Mode().Perm() != 0o700 {
		t.Fatalf("folder mode %v, want 0700", info.Mode().Perm())
	}
}
