package release

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"
)

// PwshImage runs install.ps1 for real: PowerShell 7.4 on Linux, in a throwaway container with
// no network (the release is served on the container's own loopback). Pinned by tag; the
// digest when this was written is sha256:62300a213a9293916333df2b014cd3a8f22fb0b0b65f2bb446aaf436bcf8c868.
// Fetch it once with `just cli::setup-pwsh`. Windows PowerShell 5.1 itself can't run here.
const PwshImage = "mcr.microsoft.com/powershell:7.4-ubuntu-22.04"

func readPs1(t *testing.T) string {
	t.Helper()
	data, err := os.ReadFile("install.ps1")
	if err != nil {
		t.Fatal(err)
	}
	return string(data)
}

// code drops comments and string contents, keeping the quotes, so checks only see code.
func code(src string) string {
	var b strings.Builder
	for _, line := range strings.Split(src, "\n") {
		inSingle, inDouble := false, false
		for i := 0; i < len(line); i++ {
			c := line[i]
			switch {
			case inSingle:
				if c == '\'' {
					if i+1 < len(line) && line[i+1] == '\'' {
						i++
						continue
					}
					inSingle = false
					b.WriteByte(c)
				}
			case inDouble:
				if c == '`' {
					i++
					continue
				}
				if c == '"' {
					inDouble = false
					b.WriteByte(c)
				}
			case c == '#':
				i = len(line)
			case c == '\'':
				inSingle = true
				b.WriteByte(c)
			case c == '"':
				inDouble = true
				b.WriteByte(c)
			default:
				b.WriteByte(c)
			}
		}
		b.WriteByte('\n')
	}
	return b.String()
}

func TestInstallPs1Static(t *testing.T) {
	src := readPs1(t)
	body := code(src)
	if regexp.MustCompile(`(?i)\bexit\b`).MatchString(body) {
		t.Error("`exit` would close the window that ran `irm | iex`; use throw")
	}
	if regexp.MustCompile(`(?i)\$(script|global):`).MatchString(body) {
		t.Error("don't leak variables into the caller's session ($script:/$global:)")
	}
	if regexp.MustCompile(`(?i)SetEnvironmentVariable\(\s*'Path'`).MatchString(src) {
		t.Error("[Environment]::SetEnvironmentVariable('Path') flattens REG_EXPAND_SZ; edit the registry value")
	}
	if !strings.Contains(src, "DoNotExpandEnvironmentNames") {
		t.Error("read the user Path without expanding %VARIABLES%")
	}
	if regexp.MustCompile(`(?i)BigInteger|Ed25519`).MatchString(body) {
		t.Error("no hand-written crypto: verify with .NET's RSA")
	}
	for _, placeholder := range []string{"@@PATHCREATORS_URL@@", "@@CREATOR_VERSION@@", "@@SIGNING_KEY_MODULUS@@", "@@SIGNING_KEY_EXPONENT@@"} {
		if !strings.Contains(src, "= '"+placeholder+"'") {
			t.Errorf("%s must be assigned in single quotes", placeholder)
		}
	}
	// PowerShell variable names ignore case: $i in a loop is the same variable as $I.
	seen := map[string]string{}
	for _, m := range regexp.MustCompile(`\$([A-Za-z_][A-Za-z0-9_]*)`).FindAllStringSubmatch(body, -1) {
		key := strings.ToLower(m[1])
		if prev, ok := seen[key]; ok && prev != m[1] {
			t.Errorf("$%s and $%s are the same variable in PowerShell", prev, m[1])
		}
		seen[key] = m[1]
	}
}

type psResult struct {
	Exit      int    `json:"exit"`
	Output    string `json:"output"`
	Installed bool   `json:"installed"`
	Log       string `json:"log"`
}

// The driver runs inside the container: a loopback HTTP server for /work/<case>/, then the
// real one-liner (`irm … | iex`) in a fresh pwsh per case, then an alias check.
const psDriver = `
$ErrorActionPreference = 'Stop'
$port = 18080
$null = Start-ThreadJob -ArgumentList $port -ScriptBlock {
    param($port)
    $listener = [System.Net.HttpListener]::new()
    $listener.Prefixes.Add("http://127.0.0.1:$port/")
    $listener.Start()
    while ($true) {
        $ctx = $listener.GetContext()
        $path = $ctx.Request.Url.AbsolutePath
        $ctx.Response.StatusCode = 404
        if ($path -match '^/([a-z0-9-]+)/api/creator/(?:download/)?([A-Za-z0-9._-]+)$') {
            $file = "/work/$($Matches[1])/$($Matches[2])"
            if (Test-Path -LiteralPath $file -PathType Leaf) {
                $bytes = [IO.File]::ReadAllBytes($file)
                $ctx.Response.StatusCode = 200
                $ctx.Response.OutputStream.Write($bytes, 0, $bytes.Length)
            }
        }
        $ctx.Response.Close()
    }
}
for ($i = 0; $i -lt 100; $i++) {
    try { $null = Invoke-WebRequest "http://127.0.0.1:$port/" -SkipHttpErrorCheck; break } catch { Start-Sleep -Milliseconds 100 }
}
foreach ($case in Get-Content /work/cases.txt) {
    $dir = "/tmp/install-$case"
    $env:CREATOR_INSTALL_DIR = $dir
    $env:CREATOR_FAKE_LOG = "/tmp/log-$case"
    $env:PATHCREATORS_NO_LOGIN = '1'
    $env:PROCESSOR_ARCHITECTURE = 'AMD64'
    $output = & pwsh -NoProfile -NonInteractive -Command "irm http://127.0.0.1:$port/$case/api/creator/install.ps1 | iex" *>&1 | Out-String
    $exitCode = $LASTEXITCODE
    $log = ''
    if (Test-Path $env:CREATOR_FAKE_LOG) { $log = Get-Content -Raw $env:CREATOR_FAKE_LOG }
    @{ exit = $exitCode; output = $output; installed = (Test-Path "$dir/creator.exe"); log = $log } |
        ConvertTo-Json | Set-Content "/work/$case/result.json"
}
$errors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile('/work/install.ps1', [ref]$null, [ref]$errors)
$names = $ast.FindAll({ $args[0] -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true) | ForEach-Object Name
$clashes = @($names | Where-Object { Get-Alias -Name $_ -ErrorAction SilentlyContinue })
$clashes += @($errors | ForEach-Object { "parse error: $_" })
Set-Content /work/aliases.txt ($clashes -join "` + "`" + `n")
# The listener thread would keep pwsh alive.
[Environment]::Exit(0)
`

// needPwsh skips loudly when Docker or the image is missing (like the browser tests), and fails
// when CI is set.
func needPwsh(t *testing.T) {
	t.Helper()
	why := ""
	if _, err := exec.LookPath("docker"); err != nil {
		why = "Docker is not installed"
	} else if err := exec.Command("docker", "image", "inspect", PwshImage).Run(); err != nil {
		why = PwshImage + " is not pulled (run: just cli::setup-pwsh)"
	}
	if why == "" {
		return
	}
	fmt.Fprintf(os.Stderr, "\n#############################################################\n"+
		"#  SKIPPING the PowerShell installer run: %s.\n"+
		"#############################################################\n\n", why)
	if os.Getenv("CI") != "" {
		t.Fatalf("CI is set, so a missing PowerShell image is a failure: %s", why)
	}
	t.Skip(why)
}

// TestInstallPs1RunsInPowerShell installs from a local, signed release with the real one-liner,
// and checks every refusal: tampered binary, swapped checksums, a stranger's key, a replayed
// older release, and an installer without a key.
func TestInstallPs1RunsInPowerShell(t *testing.T) {
	needPwsh(t)
	work := t.TempDir()
	good, stranger := keys(t)
	files := func() map[string][]byte {
		return map[string][]byte{
			"creator_windows_amd64.exe": []byte(fakeCreator),
			"creator_windows_arm64.exe": []byte("MZ other"),
			"creator_linux_amd64":       []byte("ELF not for Windows"),
		}
	}
	cases := map[string]func(r *releaseDir) (scriptKey bool){
		"ok": func(*releaseDir) bool { return true },
		"tampered": func(r *releaseDir) bool {
			r.write("creator_windows_amd64.exe", []byte("#!/bin/sh\necho evil\n"))
			return true
		},
		"swapped": func(r *releaseDir) bool {
			r.write("creator_windows_amd64.exe", []byte("#!/bin/sh\necho evil\n"))
			r.write("SHA256SUMS", r.sums(version))
			return true
		},
		"stranger": func(r *releaseDir) bool {
			r.write("creator_windows_amd64.exe", []byte("#!/bin/sh\necho evil\n"))
			r.sign(r.sums(version), stranger)
			return true
		},
		"replayed": func(r *releaseDir) bool { r.sign(r.sums("1.2.2"), good); return true },
		"nokey":    func(*releaseDir) bool { return false },
	}
	var names []string
	for name, change := range cases {
		names = append(names, name)
		r := newRelease(t, files(), version)
		withKey := change(r)
		key := good
		if !withKey {
			key = nil
		}
		dir := filepath.Join(work, name)
		if err := os.CopyFS(dir, os.DirFS(r.dir)); err != nil {
			t.Fatal(err)
		}
		script := render(t, "install.ps1", "http://127.0.0.1:18080/"+name, version, key)
		if err := os.WriteFile(filepath.Join(dir, "install.ps1"), []byte(script), 0o644); err != nil {
			t.Fatal(err)
		}
	}
	src, _ := os.ReadFile("install.ps1")
	must(t, os.WriteFile(filepath.Join(work, "install.ps1"), src, 0o644))
	must(t, os.WriteFile(filepath.Join(work, "cases.txt"), []byte(strings.Join(names, "\n")+"\n"), 0o644))
	must(t, os.WriteFile(filepath.Join(work, "driver.ps1"), []byte(psDriver), 0o644))
	must(t, os.Chmod(work, 0o777)) // the container user writes results here

	suffix := make([]byte, 4)
	_, _ = rand.Read(suffix)
	name := "pc-e06s1-pwsh-" + hex.EncodeToString(suffix)
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Minute)
	defer cancel()
	cmd := exec.CommandContext(ctx, "docker", "run", "--rm", "--name", name, "--network", "none",
		"--user", fmt.Sprintf("%d:%d", os.Getuid(), os.Getgid()), "-e", "HOME=/tmp",
		"-v", work+":/work", PwshImage, "pwsh", "-NoProfile", "-File", "/work/driver.ps1")
	out, err := cmd.CombinedOutput()
	t.Cleanup(func() { _ = exec.Command("docker", "rm", "-f", name).Run() })
	if err != nil {
		t.Fatalf("the PowerShell container failed: %v\n%s", err, out)
	}

	aliases, _ := os.ReadFile(filepath.Join(work, "aliases.txt"))
	if strings.TrimSpace(string(aliases)) != "" {
		t.Errorf("functions shadowed by built-in aliases, or parse errors:\n%s", aliases)
	}
	want := map[string]string{
		"tampered": "does not match its checksum",
		"swapped":  "not signed by PathCreators",
		"stranger": "not signed by PathCreators",
		"replayed": "instead of " + version,
		"nokey":    "has no signing key",
	}
	for _, c := range names {
		var r psResult
		data, err := os.ReadFile(filepath.Join(work, c, "result.json"))
		if err != nil {
			t.Fatalf("%s: no result (%v)\ncontainer output:\n%s", c, err, out)
		}
		must(t, json.Unmarshal(data, &r))
		if c == "ok" {
			if r.Exit != 0 || !r.Installed || r.Log != "config server http://127.0.0.1:18080/ok\n" {
				t.Errorf("ok: exit %d, installed %v, log %q\n%s", r.Exit, r.Installed, r.Log, r.Output)
			}
			for _, s := range []string{"signed by PathCreators", "matches its SHA-256 checksum", "Creator " + version} {
				if !strings.Contains(r.Output, s) {
					t.Errorf("ok: output lacks %q:\n%s", s, r.Output)
				}
			}
			continue
		}
		if r.Exit == 0 || r.Installed || r.Log != "" || !strings.Contains(r.Output, want[c]) {
			t.Errorf("%s: should be refused with %q; exit %d, installed %v, log %q\n%s",
				c, want[c], r.Exit, r.Installed, r.Log, r.Output)
		}
	}
}

func must(t *testing.T, err error) {
	t.Helper()
	if err != nil {
		t.Fatal(err)
	}
}
