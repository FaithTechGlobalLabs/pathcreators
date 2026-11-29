package release

import (
	"archive/tar"
	"archive/zip"
	"bytes"
	"compress/gzip"
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"crypto/x509"
	"debug/elf"
	"debug/macho"
	"debug/pe"
	"encoding/base64"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"encoding/pem"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"strings"
	"testing"
	"time"
)

// TestReleaseOutput checks a release folder the release pipeline produced, the way a
// builder's computer meets it (E14.S4). `cli/release/pipeline.sh verify` runs it, in the
// release workflow and in `just release-dry-run`; on its own it skips:
//
//	CREATOR_RELEASE_UNDER_TEST       the release folder (SHA256SUMS, binaries, archives, scripts)
//	CREATOR_PLUGIN_UNDER_TEST        the plugin channel
//	CREATOR_RELEASE_PUBLIC_KEY_FILE  the public key built into creator (PEM)
//	CREATOR_RELEASE_EXPECT_VERSION   the version the folder must be signed for
func TestReleaseOutput(t *testing.T) {
	dir := os.Getenv("CREATOR_RELEASE_UNDER_TEST")
	if dir == "" {
		t.Skip("checks a pipeline's output: run `just release-dry-run` (sets CREATOR_RELEASE_UNDER_TEST)")
	}
	r := loadUnderTest(t, dir)

	t.Run("signed checksum list", func(t *testing.T) {
		version, sums := verifiedSums(t, r.dir, r.key)
		if version != r.version {
			t.Fatalf("SHA256SUMS is signed for %q, want %q", version, r.version)
		}
		for _, target := range releaseTargets {
			if _, ok := sums[target.file()]; !ok {
				t.Errorf("SHA256SUMS does not list %s", target.file())
			}
		}
		entries, _ := os.ReadDir(r.dir)
		for _, e := range entries {
			if strings.HasPrefix(e.Name(), "creator_") {
				if _, ok := sums[e.Name()]; !ok {
					t.Errorf("%s is in the folder but not in SHA256SUMS", e.Name())
				}
			}
		}
		for _, script := range []string{"install.sh", "install.ps1"} {
			data, err := os.ReadFile(filepath.Join(r.dir, script))
			if err != nil || !bytes.Contains(data, []byte("@@CREATOR_VERSION@@")) {
				t.Errorf("%s is missing or not the template the server fills in", script)
			}
		}
	})

	t.Run("binaries", func(t *testing.T) {
		for _, target := range releaseTargets {
			t.Run(target.os+"_"+target.arch, func(t *testing.T) {
				path := filepath.Join(r.dir, target.file())
				data, err := os.ReadFile(path)
				if err != nil {
					t.Fatal(err)
				}
				if !bytes.Contains(data, []byte(r.keyB64)) {
					t.Error("the release public key is not built in (release.SigningKey)")
				}
				if !bytes.Contains(data, []byte(r.version)) {
					t.Errorf("the version %s is not built in", r.version)
				}
				t.Log(target.check(t, path))
			})
		}
	})

	t.Run("archives hold the same binaries", func(t *testing.T) {
		for _, target := range releaseTargets {
			want, err := os.ReadFile(filepath.Join(r.dir, target.file()))
			if err != nil {
				t.Fatal(err)
			}
			name, got := archived(t, filepath.Join(r.dir, target.archive(r.version)))
			if name != target.archivedName() || !bytes.Equal(got, want) {
				t.Errorf("%s holds %q, which is not %s", target.archive(r.version), name, target.file())
			}
		}
	})

	t.Run("plugin channel", func(t *testing.T) {
		pluginDir := os.Getenv("CREATOR_PLUGIN_UNDER_TEST")
		if pluginDir == "" {
			t.Skip("CREATOR_PLUGIN_UNDER_TEST is not set")
		}
		version, sums := verifiedSums(t, pluginDir, r.key)
		bundle := "faithtech-plugin_" + version + ".tar.gz"
		if _, ok := sums[bundle]; !ok {
			t.Fatalf("the channel's version %s has no bundle", version)
		}
		manifest := tarFile(t, filepath.Join(pluginDir, bundle), "./.claude-plugin/plugin.json")
		var plugin struct{ Name, Version string }
		if err := json.Unmarshal(manifest, &plugin); err != nil {
			t.Fatal(err)
		}
		if plugin.Name != "faithtech" || plugin.Version != version {
			t.Errorf("bundle manifest is %s %s, want faithtech %s", plugin.Name, plugin.Version, version)
		}
	})

	t.Run("install.sh one-liner", func(t *testing.T) {
		r.installSh(t)
	})

	t.Run("install.ps1 in PowerShell 7", func(t *testing.T) {
		r.installPs1(t)
	})
}

type underTest struct {
	dir     string
	version string
	key     *rsa.PublicKey
	keyB64  string
}

func loadUnderTest(t *testing.T, dir string) *underTest {
	t.Helper()
	version := os.Getenv("CREATOR_RELEASE_EXPECT_VERSION")
	keyFile := os.Getenv("CREATOR_RELEASE_PUBLIC_KEY_FILE")
	if version == "" || keyFile == "" {
		t.Fatal("set CREATOR_RELEASE_EXPECT_VERSION and CREATOR_RELEASE_PUBLIC_KEY_FILE too")
	}
	data, err := os.ReadFile(keyFile)
	if err != nil {
		t.Fatal(err)
	}
	block, _ := pem.Decode(data)
	if block == nil {
		t.Fatalf("%s is not PEM", keyFile)
	}
	parsed, err := x509.ParsePKIXPublicKey(block.Bytes)
	if err != nil {
		t.Fatal(err)
	}
	key, ok := parsed.(*rsa.PublicKey)
	if !ok || key.N.BitLen() < 3072 {
		t.Fatal("the release key must be RSA, 3072 bits or more")
	}
	return &underTest{dir: dir, version: version, key: key, keyB64: base64.StdEncoding.EncodeToString(block.Bytes)}
}

// verifiedSums checks SHA256SUMS.sig with the key (as openssl and .NET do) and every listed
// file against its checksum, and returns the signed version and the sums.
func verifiedSums(t *testing.T, dir string, key *rsa.PublicKey) (string, map[string]string) {
	t.Helper()
	sums, err := os.ReadFile(filepath.Join(dir, "SHA256SUMS"))
	if err != nil {
		t.Fatal(err)
	}
	sig, err := os.ReadFile(filepath.Join(dir, "SHA256SUMS.sig"))
	if err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256(sums)
	if err := rsa.VerifyPKCS1v15(key, crypto.SHA256, digest[:], sig); err != nil {
		t.Fatalf("%s/SHA256SUMS is not signed by the release key: %v", dir, err)
	}
	lines := strings.Split(strings.TrimSpace(string(sums)), "\n")
	version, ok := strings.CutPrefix(lines[0], "version ")
	if !ok {
		t.Fatal("SHA256SUMS must start with a version line")
	}
	out := map[string]string{}
	for _, line := range lines[1:] {
		sum, name, ok := strings.Cut(line, "  ")
		if !ok {
			t.Fatalf("odd SHA256SUMS line %q", line)
		}
		data, err := os.ReadFile(filepath.Join(dir, name))
		if err != nil {
			t.Fatalf("%s is listed but missing: %v", name, err)
		}
		got := sha256.Sum256(data)
		if hex.EncodeToString(got[:]) != sum {
			t.Errorf("%s does not match its checksum", name)
		}
		out[name] = sum
	}
	return version, out
}

type releaseTarget struct{ os, arch string }

var releaseTargets = []releaseTarget{
	{"darwin", "amd64"}, {"darwin", "arm64"}, {"linux", "amd64"},
	{"linux", "arm64"}, {"windows", "amd64"}, {"windows", "arm64"},
}

func (r releaseTarget) file() string {
	if r.os == "windows" {
		return "creator_windows_" + r.arch + ".exe"
	}
	return "creator_" + r.os + "_" + r.arch
}

func (r releaseTarget) archive(version string) string {
	if r.os == "windows" {
		return fmt.Sprintf("creator_%s_windows_%s.zip", version, r.arch)
	}
	return fmt.Sprintf("creator_%s_%s_%s.tar.gz", version, r.os, r.arch)
}

func (r releaseTarget) archivedName() string {
	if r.os == "windows" {
		return "creator.exe"
	}
	return "creator"
}

// The oldest systems D-12 supports: macOS 13, Windows 10, any Linux (a static binary).
const (
	minMacOS   = 13
	minWindows = 10
)

// check reads the executable's headers: the right format and CPU, runs on the oldest supported
// OS, and (macOS) carries a code signature, which Apple Silicon needs to run it at all.
func (r releaseTarget) check(t *testing.T, path string) string {
	t.Helper()
	switch r.os {
	case "darwin":
		f, err := macho.Open(path)
		if err != nil {
			t.Fatalf("not a Mach-O executable: %v", err)
		}
		defer f.Close()
		want := map[string]macho.Cpu{"amd64": macho.CpuAmd64, "arm64": macho.CpuArm64}[r.arch]
		if f.Cpu != want {
			t.Errorf("CPU %v, want %v", f.Cpu, want)
		}
		minos, signature := machoInfo(t, path, f)
		if minos == "" {
			t.Error("no minimum macOS version in the binary")
		} else if major := strings.Split(minos, ".")[0]; atoi(major) > minMacOS {
			t.Errorf("needs macOS %s, but macOS %d is supported", minos, minMacOS)
		}
		if r.arch == "arm64" && signature == "none" {
			t.Error("Apple Silicon refuses to run arm64 code with no signature at all")
		}
		return fmt.Sprintf("Mach-O %v, macOS %s or later, code signature: %s", f.Cpu, minos, signature)
	case "linux":
		f, err := elf.Open(path)
		if err != nil {
			t.Fatalf("not an ELF executable: %v", err)
		}
		defer f.Close()
		want := map[string]elf.Machine{"amd64": elf.EM_X86_64, "arm64": elf.EM_AARCH64}[r.arch]
		if f.Machine != want {
			t.Errorf("machine %v, want %v", f.Machine, want)
		}
		for _, p := range f.Progs {
			if p.Type == elf.PT_INTERP {
				t.Error("dynamically linked: it would depend on the distribution's libc")
			}
		}
		return fmt.Sprintf("ELF %v, statically linked", f.Machine)
	default:
		f, err := pe.Open(path)
		if err != nil {
			t.Fatalf("not a PE executable: %v", err)
		}
		defer f.Close()
		want := map[string]uint16{"amd64": pe.IMAGE_FILE_MACHINE_AMD64, "arm64": pe.IMAGE_FILE_MACHINE_ARM64}[r.arch]
		if f.Machine != want {
			t.Errorf("machine %#x, want %#x", f.Machine, want)
		}
		oh, ok := f.OptionalHeader.(*pe.OptionalHeader64)
		if !ok {
			t.Fatal("not a 64-bit PE")
		}
		if oh.Subsystem != pe.IMAGE_SUBSYSTEM_WINDOWS_CUI {
			t.Errorf("subsystem %d, want a console program", oh.Subsystem)
		}
		if int(oh.MajorSubsystemVersion) > minWindows {
			t.Errorf("needs Windows %d.%d", oh.MajorSubsystemVersion, oh.MinorSubsystemVersion)
		}
		signed := "none"
		if dd := oh.DataDirectory[pe.IMAGE_DIRECTORY_ENTRY_SECURITY]; dd.Size > 0 {
			signed = fmt.Sprintf("Authenticode (%d bytes)", dd.Size)
		}
		return fmt.Sprintf("PE %#x console, Windows %d.%d or later, signature: %s",
			f.Machine, oh.MajorSubsystemVersion, oh.MinorSubsystemVersion, signed)
	}
}

func atoi(s string) int {
	n := 0
	for _, c := range s {
		if c < '0' || c > '9' {
			return 1 << 30
		}
		n = n*10 + int(c-'0')
	}
	return n
}

// machoInfo returns the minimum macOS version and the kind of code signature: "none",
// "ad-hoc" (what the Go linker writes), or "certificate" (codesign with a Developer ID).
func machoInfo(t *testing.T, path string, f *macho.File) (string, string) {
	t.Helper()
	const (
		lcCodeSignature = 0x1d
		lcVersionMin    = 0x24
		lcBuildVersion  = 0x32
	)
	minos, signature := "", "none"
	for _, load := range f.Loads {
		raw := load.Raw()
		if len(raw) < 16 {
			continue
		}
		switch f.ByteOrder.Uint32(raw[0:4]) {
		case lcBuildVersion: // cmd, cmdsize, platform, minos (xxxx.yy.zz)
			v := f.ByteOrder.Uint32(raw[12:16])
			minos = fmt.Sprintf("%d.%d", v>>16, (v>>8)&0xff)
		case lcVersionMin: // cmd, cmdsize, version, sdk
			v := f.ByteOrder.Uint32(raw[8:12])
			minos = fmt.Sprintf("%d.%d", v>>16, (v>>8)&0xff)
		case lcCodeSignature: // cmd, cmdsize, dataoff, datasize
			signature = codeSignatureKind(t, path, f.ByteOrder.Uint32(raw[8:12]), f.ByteOrder.Uint32(raw[12:16]))
		}
	}
	return minos, signature
}

// codeSignatureKind reads the signature's SuperBlob (big-endian): a CodeDirectory with the
// ad-hoc flag, or a CMS blob with a certificate chain.
func codeSignatureKind(t *testing.T, path string, off, size uint32) string {
	t.Helper()
	fh, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer fh.Close()
	blob := make([]byte, size)
	if _, err := fh.ReadAt(blob, int64(off)); err != nil || len(blob) < 12 {
		return "unreadable"
	}
	be := binary.BigEndian
	if be.Uint32(blob[0:4]) != 0xfade0cc0 {
		return "unreadable"
	}
	count := be.Uint32(blob[8:12])
	adhoc, cms := false, false
	for i := uint32(0); i < count && 12+8*i+8 <= uint32(len(blob)); i++ {
		typ := be.Uint32(blob[12+8*i:])
		at := be.Uint32(blob[16+8*i:])
		if at+16 > uint32(len(blob)) {
			continue
		}
		switch {
		case typ == 0 && be.Uint32(blob[at:]) == 0xfade0c02: // CodeDirectory: flags at +12
			adhoc = be.Uint32(blob[at+12:])&0x2 != 0
		case typ == 0x10000 && be.Uint32(blob[at+4:]) > 8: // CMS signature, not empty
			cms = true
		}
	}
	switch {
	case cms && !adhoc:
		return "certificate"
	case adhoc:
		return "ad-hoc"
	default:
		return "unknown"
	}
}

// archived returns the single file inside a release archive.
func archived(t *testing.T, path string) (string, []byte) {
	t.Helper()
	if strings.HasSuffix(path, ".zip") {
		zr, err := zip.OpenReader(path)
		if err != nil {
			t.Fatal(err)
		}
		defer zr.Close()
		if len(zr.File) != 1 {
			t.Fatalf("%s holds %d files", path, len(zr.File))
		}
		rc, err := zr.File[0].Open()
		if err != nil {
			t.Fatal(err)
		}
		defer rc.Close()
		data, _ := io.ReadAll(rc)
		return zr.File[0].Name, data
	}
	var name string
	var data []byte
	forTar(t, path, func(h *tar.Header, r io.Reader) {
		if h.Typeflag != tar.TypeReg {
			return
		}
		if name != "" {
			t.Fatalf("%s holds more than one file", path)
		}
		name = h.Name
		data, _ = io.ReadAll(r)
	})
	return name, data
}

func tarFile(t *testing.T, path, want string) []byte {
	t.Helper()
	var data []byte
	forTar(t, path, func(h *tar.Header, r io.Reader) {
		if h.Name == want {
			data, _ = io.ReadAll(r)
		}
	})
	if data == nil {
		t.Fatalf("%s has no %s", path, want)
	}
	return data
}

func forTar(t *testing.T, path string, each func(*tar.Header, io.Reader)) {
	t.Helper()
	fh, err := os.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	defer fh.Close()
	gz, err := gzip.NewReader(fh)
	if err != nil {
		t.Fatal(err)
	}
	tr := tar.NewReader(gz)
	for {
		h, err := tr.Next()
		if err == io.EOF {
			return
		}
		if err != nil {
			t.Fatal(err)
		}
		each(h, tr)
	}
}

// installSh runs the real one-liner against the folder, served like /api/creator does, in
// every POSIX shell here, then runs the installed creator.
func (r *underTest) installSh(t *testing.T) {
	name := fmt.Sprintf("creator_%s_%s", runtime.GOOS, runtime.GOARCH)
	want, err := os.ReadFile(filepath.Join(r.dir, name))
	if err != nil {
		t.Skipf("no build for this computer (%s)", name)
	}
	for _, tool := range []string{"curl", "openssl"} {
		if _, err := exec.LookPath(tool); err != nil {
			t.Skipf("%s is not installed", tool)
		}
	}
	mux := http.NewServeMux()
	mux.HandleFunc("GET /api/creator/download/{name}", func(w http.ResponseWriter, req *http.Request) {
		http.ServeFile(w, req, filepath.Join(r.dir, filepath.Base(req.PathValue("name"))))
	})
	var script string
	mux.HandleFunc("GET /api/creator/install.sh", func(w http.ResponseWriter, _ *http.Request) {
		_, _ = w.Write([]byte(script))
	})
	server := httptest.NewServer(mux) // a free port, chosen by the OS
	defer server.Close()
	script = renderPublic(t, filepath.Join(r.dir, "install.sh"), server.URL, r.version, r.key)

	for _, shell := range shells(t) {
		t.Run(shell, func(t *testing.T) {
			home := t.TempDir()
			env := []string{"HOME=" + home, "PATH=" + os.Getenv("PATH"), "TMPDIR=" + home,
				"XDG_CONFIG_HOME=" + filepath.Join(home, ".config"), "PATHCREATORS_NO_LOGIN=1"}
			cmd := exec.Command("sh", "-c", fmt.Sprintf("curl -fsSL %s/api/creator/install.sh | %s", server.URL, shell))
			cmd.Env = env
			out, err := cmd.CombinedOutput()
			if err != nil {
				t.Fatalf("install failed: %v\n%s", err, out)
			}
			for _, s := range []string{"signed by PathCreators", "matches its SHA-256 checksum", "Creator " + r.version} {
				if !strings.Contains(string(out), s) {
					t.Errorf("output lacks %q:\n%s", s, out)
				}
			}
			bin := filepath.Join(home, ".local", "bin", "creator") // the default: no admin needed
			got, err := os.ReadFile(bin)
			if err != nil || !bytes.Equal(got, want) {
				t.Fatalf("%s is not the release binary (%v)", bin, err)
			}
			v := exec.Command(bin, "--version")
			v.Env = env
			vout, err := v.CombinedOutput()
			if err != nil || !strings.Contains(string(vout), r.version) {
				t.Fatalf("creator --version: %v\n%s", err, vout)
			}
			t.Logf("installed %s; creator --version: %s", bin, strings.TrimSpace(string(vout)))
		})
	}
}

// installPs1 runs `irm … | iex` in the PowerShell 7 container against the folder. The Windows
// binary can't run on Linux, so the installer gets as far as starting creator.exe: both checks
// must pass and the verified file must be in place.
func (r *underTest) installPs1(t *testing.T) {
	needPwsh(t)
	work := t.TempDir()
	caseDir := filepath.Join(work, "ok")
	must(t, os.CopyFS(caseDir, os.DirFS(r.dir)))
	script := renderPublic(t, filepath.Join(r.dir, "install.ps1"), "http://127.0.0.1:18080/ok", r.version, r.key)
	must(t, os.WriteFile(filepath.Join(caseDir, "install.ps1"), []byte(script), 0o644))
	src, _ := os.ReadFile(filepath.Join(r.dir, "install.ps1"))
	must(t, os.WriteFile(filepath.Join(work, "install.ps1"), src, 0o644))
	must(t, os.WriteFile(filepath.Join(work, "cases.txt"), []byte("ok\n"), 0o644))
	// Install where the test can read it back. Port 18080 is on the container's own loopback
	// (--network none), so it can't meet anything else on this machine.
	driver := strings.Replace(psDriver, `$dir = "/tmp/install-$case"`, `$dir = "/work/install-$case"`, 1)
	must(t, os.WriteFile(filepath.Join(work, "driver.ps1"), []byte(driver), 0o644))
	must(t, filepath.Walk(work, func(p string, _ os.FileInfo, err error) error {
		if err != nil {
			return err
		}
		return os.Chmod(p, 0o777)
	}))

	suffix := make([]byte, 4)
	_, _ = rand.Read(suffix)
	name := "pc-e14s4-pwsh-" + hex.EncodeToString(suffix)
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
	var res psResult
	data, err := os.ReadFile(filepath.Join(caseDir, "result.json"))
	if err != nil {
		t.Fatalf("no result (%v)\n%s", err, out)
	}
	must(t, json.Unmarshal(data, &res))
	for _, s := range []string{"Creator " + r.version + " is signed by PathCreators", "matches its SHA-256 checksum"} {
		if !strings.Contains(res.Output, s) {
			t.Errorf("output lacks %q:\n%s", s, res.Output)
		}
	}
	if res.Exit != 0 && !regexp.MustCompile(`(?i)exec format|cannot run|failed to run|An error occurred trying to start process|not a valid application`).MatchString(res.Output) {
		t.Errorf("the installer failed before starting creator.exe:\n%s", res.Output)
	}
	want, _ := os.ReadFile(filepath.Join(r.dir, "creator_windows_amd64.exe"))
	got, err := os.ReadFile(filepath.Join(work, "install-ok", "creator.exe"))
	if err != nil || !bytes.Equal(got, want) {
		t.Fatalf("creator.exe is not the verified release binary (%v)\n%s", err, res.Output)
	}
	t.Logf("PowerShell %s: signature and checksum verified, creator.exe installed (running it needs Windows)", PwshImage)
}
