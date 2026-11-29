# Creator device matrix (E14.S4.T2)

Where the Creator installers have been checked, how, and what still needs a real machine before
go-live. The supported systems are D-12: **macOS 13+, Windows 10/11, Ubuntu 22.04+**, installed
without admin rights wherever the OS allows it.

The install is the decided one (`docs/vendor/code-signing.md`): a scripted one-liner that checks
an RSA-3072 signature on `SHA256SUMS` (with a signed version line) and the binary's SHA-256, then
installs into the user's own folders. Certificates (Apple notarisation, Windows Authenticode) are
optional pipeline steps that switch on when their secrets exist.

## How to re-run it

```sh
just release-dry-run           # the release pipeline, locally, with a generated key
just release-device-matrix     # the Linux containers and the PowerShell 5.1 static check
```

`pipeline.sh verify` (part of the dry run and of the release workflow) also runs
`go test ./release -run TestReleaseOutput` against the output: the binary header checks below,
`install.sh` in every local POSIX shell, and `install.ps1` in the PowerShell 7 container.

Every container is named `pc-e14s4-*`, runs with `--network none` and shares its network
namespace only with a busybox file server serving the release the storage's `channel.json` points
at (`/api/creator/download/…`) and `install.sh` rendered by the API's own code
(`resolve_folder` + `render_script`). Base images are pinned by digest. Containers and images are
removed at the end.

## Results (2026-11-29, Creator 0.0.1-next dry-run build)

### Linux: the one-liner, end to end, as an ordinary user

Each image is the distribution's base image plus `curl` (or `wget`) and `openssl`, as on a
desktop install, and a non-root user `builder` with no sudo. The one-liner installs to
`~/.local/bin/creator`; then `creator --version` and `creator doctor` run.

| Device | One-liner | openssl | Installed, no admin | `creator --version` | `creator doctor` |
| --- | --- | --- | --- | --- | --- |
| Ubuntu 22.04.5 LTS | `curl … \| sh`: pass | OpenSSL 3.0.2 | yes, uid 1000 | 0.0.1-next | ran to the end |
| Ubuntu 22.04.5 LTS, wget only (the desktop has no curl) | `wget -qO- … \| sh`: pass | OpenSSL 3.0.2 | yes | 0.0.1-next | ran to the end |
| Ubuntu 24.04.5 LTS | `curl … \| sh`: pass | OpenSSL 3.0.13 | yes, uid 1001 | 0.0.1-next | ran to the end |
| Debian 12 (bookworm) | `curl … \| sh`: pass | OpenSSL 3.0.22 | yes | 0.0.1-next | ran to the end |
| Alpine 3.22 with LibreSSL (stand-in for macOS's `/usr/bin/openssl`) | `curl … \| sh`: pass | LibreSSL 4.1.2 | yes | 0.0.1-next | ran to the end |

`creator doctor` in every container: 3 OK (computer type, other AI credentials, keychain), 1 WARN
(Claude Code not installed), 6 SKIP, 3 FAIL, all three expected with no PathCreators server behind
the file server (not signed in, no Claude Code settings, no gateway). Exit code 1, as designed.
With no desktop keyring (no D-Bus) the keychain check passes on the documented file fallback
(`~/.config/pathcreators/credentials.json`, mode 0600).

Also run on this host for every build (`TestReleaseOutput`): the one-liner in `sh`, `dash`,
`bash --posix` (what macOS's `/bin/sh` is) and `busybox sh`, then `creator --version`.

### Windows

| Check | Result |
| --- | --- |
| `irm … \| iex` in PowerShell 7.4 (`mcr.microsoft.com/powershell:7.4-ubuntu-22.04`, no network) against the dry-run release | signature and checksum verified, `creator.exe` installed byte-for-byte. Running it needs Windows, so the run stops at `creator config server`. |
| The refusals (tampered binary, swapped checksums, another key, replayed release, no key) in PowerShell 7.4 | pass (`TestInstallPs1RunsInPowerShell`, part of `just test`) |
| **Windows PowerShell 5.1**: no Linux image provides it (it needs a Windows host for Windows containers). Static check instead: PSScriptAnalyzer 1.25.0, `PSUseCompatibleSyntax` (5.1, 7.0), `PSUseCompatibleCommands` and `PSUseCompatibleTypes` against the Windows 10 Pro 17763 / PowerShell 5.1 profile | `install.ps1`: 0 findings. Control script with three known 5.1 breakers (`??`, `-SkipHttpErrorCheck`, `System.Text.Json`): 3 findings, so the check works. |
| Authenticode signing path (jsign 7.6, throwaway self-signed certificate, `just release-dry-run --test-sign-windows`) | both `.exe` files signed, archives re-packed, `SHA256SUMS` sealed over the signed bytes, installers still verify |
| Binary headers | PE32+ console program, amd64 and arm64, subsystem version 10.0 (Windows 10 and 11) |

### macOS: static checks only

| Check | Result |
| --- | --- |
| Mach-O CPU type | amd64 and arm64 as named |
| Minimum macOS (`LC_BUILD_VERSION`) | 13.0 for both: matches D-12, nothing older is supported by this Go toolchain |
| Code signature | arm64: ad-hoc (Go linker), which Apple Silicon requires and accepts; amd64: none, which Intel Macs accept. The test reports "certificate" once the macOS signing step runs. |
| `openssl dgst -sha256 -verify` with LibreSSL | pass (Alpine LibreSSL 4.1.2 above; macOS 13–15 ship LibreSSL 3.3.x) |
| `install.sh` under `bash --posix` | pass |
| `codesign` + `notarytool` step | written, not run: needs a Mac runner and Apple secrets |

## Go-live manual matrix (real machines or VMs)

Not possible here. Run on fresh installs, as a standard (non-admin) user, with the production
release and the one-liner from the team page. Tick each cell.

| Machine | One-liner, no admin | No Gatekeeper / SmartScreen prompt | `creator --version` | `creator login` + `creator doctor` all OK | `creator` launches Claude Code | `creator update` |
| --- | --- | --- | --- | --- | --- | --- |
| macOS 13 Ventura, Apple Silicon | | | | | | |
| macOS 14 or 15, Apple Silicon | | | | | | |
| macOS 13+, Intel | | | | | | |
| Windows 10 22H2, Windows PowerShell 5.1 | | | | | | |
| Windows 11 23H2+, Windows PowerShell 5.1 | | | | | | |
| Windows 11, PowerShell 7 | | | | | | |
| Windows 11 on Arm | | | | | | |
| Ubuntu 22.04 desktop (wget only, keyring) | | | | | | |
| Ubuntu 24.04 desktop | | | | | | |

Per machine, also check:

- macOS: `xattr -l ~/.local/bin/creator` shows no `com.apple.quarantine`; `codesign -dv` shows
  ad-hoc (or the Developer ID once signing is on); the first run shows no Gatekeeper dialog.
- Windows: `Get-Item $env:LOCALAPPDATA\Programs\PathCreators\creator.exe -Stream *` shows no
  `Zone.Identifier`; the user `Path` value is still `REG_EXPAND_SZ` after install
  (`reg query HKCU\Environment /v Path`); a new terminal finds `creator`; the window that ran
  `irm | iex` stays open after a failed check.
- Managed devices (MDM, WDAC/AppLocker, Smart App Control): one machine each if the pilot has
  them. An unsigned binary may be blocked there regardless of how it was downloaded; that is the
  trigger for turning on the optional signing steps.
- Browser download of an archive (not the supported path): expect a Gatekeeper / SmartScreen
  warning while unsigned.

## Not covered here

- arm64 Linux in a container (this host has no arm64 emulation); the arm64 binaries are checked
  statically only.
- macOS signing and notarisation, and Windows signing with a trusted certificate: the pipeline
  steps exist and switch on with their secrets; they have not run.
