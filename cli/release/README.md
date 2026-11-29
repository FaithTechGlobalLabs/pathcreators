# Creator release and install scripts (E06.S1)

Decided in `docs/vendor/code-signing.md`: a **checksum-verified scripted install** with an
**RSA-signed `SHA256SUMS`**, no code-signing certificates for launch. Every platform checks the
signature with its own crypto (OpenSSL / LibreSSL, .NET); the scripts contain no crypto maths.

| File | What it is |
| --- | --- |
| `install.sh` | macOS / Linux one-liner: `curl -fsSL <server>/api/creator/install.sh \| sh` |
| `install.ps1` | Windows one-liner: `irm <server>/api/creator/install.ps1 \| iex` |
| `build-local.sh` | builds a signed release folder with GoReleaser (snapshot); `just cli::release-local` |
| `pipeline.sh` | the release pipeline, one step per subcommand; `.github/workflows/release.yml` runs it on a tag (E14.S4) |
| `dry-run.sh` | `just release-dry-run`: every pipeline step locally, with a generated key; nothing is published |
| `install-goreleaser.sh` | the pinned, checksum-verified GoReleaser the pipeline uses |
| `device-matrix.sh` | `just release-device-matrix`: the one-liner in Ubuntu/Debian/Alpine containers, PowerShell 5.1 static check (`docs/engineering/device-matrix.md`) |
| `compat-smoke.sh` | `just compat-smoke`: Creator + plugin against the installed Claude Code; `.github/workflows/compat.yml` runs it weekly with the latest release |
| `output_test.go` | checks a pipeline's output (signatures, binary headers, archives, both installers); `pipeline.sh verify` runs it |
| `install_test.go` | runs the `sh` one-liner end to end in sh, dash, `bash --posix` and busybox |
| `ps1_test.go` | runs the PowerShell one-liner for real in a network-less `pwsh` 7.4 container |

## The release folder

* `SHA256SUMS`: the first line is `version <v>`, then `sha256sum` lines for every file.
* `SHA256SUMS.sig`: RSA-3072, PKCS#1 v1.5, SHA-256 signature of `SHA256SUMS`
  (`openssl dgst -sha256 -sign`).
* the bare binaries `creator_<os>_<arch>[.exe]`, the archives, `install.sh`, `install.ps1`.

## The key built into Creator

`build-local.sh` builds the signing key's public half into creator
(`-X …/internal/release.SigningKey=<base64 DER>`; GoReleaser reads `CREATOR_SIGNING_PUBLIC_KEY`).
`creator update` and the FaithTech plugin download check against it, and refuse without it
except on a development build or a server on this computer (E06.S6,
`docs/engineering/creator.md`).

## What the installers check

1. The signature on `SHA256SUMS`, against the public key the server pinned into the script
   (`PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY`): `openssl dgst -sha256 -verify` in `install.sh`
   (OpenSSL or macOS LibreSSL; without openssl it stops and says how to get it), .NET
   `RSA.VerifyData(…, SHA256, Pkcs1)` with the key as modulus/exponent in `install.ps1`.
2. The signed `version` line equals the version the server baked into the script, so an older
   (validly signed) release put back in the folder is refused.
3. The binary for this OS/CPU matches its SHA-256 in `SHA256SUMS`.
4. Only then is it installed (`~/.local/bin/creator`, or
   `%LOCALAPPDATA%\Programs\PathCreators\creator.exe`, added to the user `Path` by editing the
   registry value so a `REG_EXPAND_SZ` stays one), and the server address is saved
   (`creator config server`). At a terminal it then runs `creator login`.

Downloads must be `https://` (plain `http://` only for `127.0.0.1` / `localhost`); curl
`--proto =https` and wget `--https-only` also refuse redirects to http. A failed check prints why
and installs nothing.

## Tests

`go test ./release` (part of `just test`) covers, for both scripts: a good install, a tampered
binary, swapped checksums, a signature by another key, a replayed older release, and a script
without a key. Keys are generated at run time. The PowerShell run needs Docker and the pinned
image (`just cli::setup-pwsh`, once); without them it prints a SKIPPING banner, and fails when
`CI` is set. It also checks that no function in `install.ps1` is shadowed by a built-in alias.
**Not run anywhere here:** Windows PowerShell 5.1 and the registry `Path` edit (Windows only).
`just release-device-matrix` checks `install.ps1` statically against the PowerShell 5.1 profile
and runs `install.sh` with LibreSSL (as on macOS).

## Build a local release

```sh
CREATOR_DEFAULT_SERVER=http://127.0.0.1:58173 just cli::release-local   # → .run/creator-release
export PATHCREATORS_CREATOR_RELEASE_DIR=$PWD/.run/creator-release   # a plain folder works too
export PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY=<the base64 line it prints>
just up
```

The development key is generated on the first run in `.run/creator-release-key/` (git-ignored,
0600). Never commit it.

## The release pipeline (E14.S4)

`.github/workflows/release.yml` runs on a `v*` tag of a commit on main. It never creates a GitHub
release and never pushes. Each step is a `pipeline.sh` subcommand, so `just release-dry-run` runs
the same code with a generated key:

| Step | Job | What it does |
| --- | --- | --- |
| `plan` | publish | which optional steps have their secrets; a notice for each one skipped, an error for a half-configured group or a macOS switch that disagrees with the secrets |
| `build` | build (no secrets) | GoReleaser (tag version) runs `go test ./...`, then builds six targets with `CREATOR_SIGNING_PUBLIC_KEY` built in; refuses a key under 3072 bits and a non-https server address |
| `sign-macos` | macos (macos-15, only when `CREATOR_MACOS_SIGNING` is `true`) | `codesign --options runtime --timestamp` with the Developer ID, `notarytool submit --wait` on a zip with the App Store Connect API key file (a zip can't be stapled; Gatekeeper checks online), darwin archives re-packed |
| `sign-windows` | publish (only with the Artifact Signing secrets) | Authenticode with jsign 7.6 (`TRUSTEDSIGNING`), RFC 3161 timestamp, signature extracted and checked, zips re-packed |
| `fetch-channel` | publish | the live plugin channel (the version `channel.json` points at); only bundles its signature vouches for are kept |
| `plugin` | publish | `creator-plugin/package.sh` with the release key |
| `seal` | publish | checks the private key is the half built into creator, writes `SHA256SUMS` (signed `version` line) and signs it |
| `verify` | publish | both signatures, the API's own `load_release`/`render_script`, `TestReleaseOutput` (`install.sh` in every shell, `install.ps1` in PowerShell 7, binary headers, archives) |
| `upload` | publish (only with `CREATOR_RELEASE_STORAGE`) | `<storage>/<version>/creator/` and `/plugin/` first (for S3, every file counted), then `channel.json` (`{"version": "<v>"}`) in one atomic write. A failed upload leaves the pointer, and the API, on the previous version; the live version is never overwritten |

Signing changes the binaries' bytes, so it runs before `seal`: `SHA256SUMS` always covers what
is served. The signed release is also kept as a workflow artifact for 30 days.

Secrets reach each step only where it needs them: the S3 credentials on `fetch-channel` and
`upload`, the release private key only between `plugin` and `seal` (written to a 0600 file
just before, deleted right after, and again in an `always()` step). Passwords go to tools through
files or the environment, never as arguments: the `.p12` password via `openssl -passin env:`
(the certificate is re-wrapped under a random one-time password for `security import`), notarisation with the API key file, the
Artifact Signing client secret as `curl --data @file`, the signing token as jsign's
`--storepass env:`. `plan` only gets presence booleans (`${{ secrets.X != '' }}`). Reading
`channel.json` treats only "not found" as "no channel yet"; any other error stops the release.
Release jobs use no caches.

## Going live (not done here: no publishing, no real key)

1. **Signing key.** On a trusted machine:
   `openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -aes-256-cbc -out key.pem`.
   In a GitHub environment `release` (required reviewers, limited to `v*` tags): secrets
   `CREATOR_SIGNING_PRIVATE_KEY` (`.secrets/` name `creator_signing_private_key`) and
   `CREATOR_SIGNING_PRIVATE_KEY_PASSWORD` (`creator_signing_private_key_password`). The public
   half (`openssl pkey -in key.pem -pubout -outform DER | openssl base64 -A`) is public: the
   repository **variable** `CREATOR_SIGNING_PUBLIC_KEY`.
2. **Public key in the API.** The same base64 line → `PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY`
   in the API's Helm values (configuration, not the storage, so whoever can write the downloads
   can't swap it). Rotation: sign the next release with the new key and change the setting in the
   same deploy.
3. **Repository variables:** `CREATOR_DEFAULT_SERVER=https://<host>`, `CREATOR_RELEASE_STORAGE`
   (`s3://<bucket>/<prefix>`, or `file:///<dir>` on a self-hosted runner that mounts the
   volume), `CREATOR_RELEASE_S3_ENDPOINT` (`https://<region>.digitaloceanspaces.com`). In
   `release`: secrets `CREATOR_RELEASE_S3_ACCESS_KEY_ID` / `CREATOR_RELEASE_S3_SECRET_ACCESS_KEY`
   (write access to that prefix only).
4. **Release storage the API reads.** Mount (or sync) the storage root as both
   `PATHCREATORS_CREATOR_RELEASE_DIR` and `PATHCREATORS_CREATOR_PLUGIN_DIR`. The API serves
   `<root>/<version>/creator` for the version `channel.json` points at, and the plugin channel
   of that version, so one pointer switches both. The platform chart has no such volume yet
   (helm-platform zone).
5. **Pinning is optional.** Unset, the API follows `channel.json`. Set
   `PATHCREATORS_CREATOR_RELEASE_VERSION` to hold Creator at a version that is still in the
   storage (e.g. during an event); the plugin channel then comes from the same version folder
   when it has one, so one pin holds both. `PATHCREATORS_CREATOR_PLUGIN_VERSION` and
   `_EVENT_PINS` pin plugin bundles within the channel.
6. **Download host.** The API at `https://<host>/api/creator/…` over HTTPS (ingress TLS). A CDN
   in front is fine: the signature covers the files, the scripts come from the API.
7. **Optional certificates** (`docs/vendor/code-signing.md`), no code change:
   - macOS: set the repository variable `CREATOR_MACOS_SIGNING=true` and, in `release`, the
     secrets `APPLE_TEAM_ID`, `APPLE_DEVELOPER_ID_CERT_P12` (base64 of the `.p12`),
     `APPLE_DEVELOPER_ID_CERT_PASSWORD`, `APPLE_NOTARY_API_KEY_ID`, `APPLE_NOTARY_API_ISSUER_ID`,
     `APPLE_NOTARY_API_KEY_P8` (base64 of the App Store Connect API key). The macos and publish
     jobs then each wait for a `release` reviewer.
     **Confirm on the first real macOS run:** the `.p12` is re-wrapped under a one-time password
     with SHA1/3DES (`-keypbe PBE-SHA1-3DES -certpbe PBE-SHA1-3DES -macalg sha1`) so `security
     import` accepts it; checked here with OpenSSL 3 and LibreSSL, not on a Mac.
   - Windows (Azure Artifact Signing), in `release`: `AZURE_ARTIFACT_SIGNING_TENANT_ID`,
     `_CLIENT_ID`, `_CLIENT_SECRET`, `_ENDPOINT` (e.g. `https://weu.codesigning.azure.net`),
     `_ACCOUNT`, `_PROFILE`; the app registration needs the "Artifact Signing Certificate Profile
     Signer" role.
   A half-configured group, or a macOS switch that disagrees with the secrets, fails the release.
8. **Device matrix** on real machines before the pilot: `docs/engineering/device-matrix.md`.
