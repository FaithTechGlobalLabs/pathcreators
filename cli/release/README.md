# Creator release and install scripts (E06.S1)

Decided in `docs/vendor/code-signing.md`: a **checksum-verified scripted install** with an
**RSA-signed `SHA256SUMS`**, no code-signing certificates for launch. Every platform checks the
signature with its own crypto (OpenSSL / LibreSSL, .NET); the scripts contain no crypto maths.

| File | What it is |
| --- | --- |
| `install.sh` | macOS / Linux one-liner: `curl -fsSL <server>/api/creator/install.sh \| sh` |
| `install.ps1` | Windows one-liner: `irm <server>/api/creator/install.ps1 \| iex` |
| `build-local.sh` | builds a signed release folder with GoReleaser (snapshot); `just cli::release-local` |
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
**Not run anywhere here:** Windows PowerShell 5.1 and the registry `Path` edit (Windows only),
and the macOS LibreSSL path.

## Build a local release

```sh
CREATOR_DEFAULT_SERVER=http://127.0.0.1:58173 just cli::release-local   # → .run/creator-release
export PATHCREATORS_CREATOR_RELEASE_DIR=$PWD/.run/creator-release
export PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY=<the base64 line it prints>
just up
```

The development key is generated on the first run in `.run/creator-release-key/` (git-ignored,
0600). Never commit it.

## Going live (not done here: no publishing, no real key)

1. **Signing key.** On a trusted machine:
   `openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -aes-256-cbc -out key.pem`.
   Store it in the release pipeline's secret store as `creator_signing_private_key`, with its
   password as `creator_signing_private_key_password`.
2. **Public key.** `openssl pkey -in key.pem -pubout | openssl pkey -pubin -outform DER |
   openssl base64 -A` → `PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY` in the API's Helm values
   (configuration, not the release folder, so whoever can write the downloads can't swap it).
   The API also serves it at `/api/creator/signing-key.pem` for checking by hand. Rotation: sign
   the next release with the new key and change the setting in the same deploy.
3. **Pin the version.** Set `PATHCREATORS_CREATOR_RELEASE_VERSION` to the release being served:
   the API then refuses to serve install scripts if the folder holds anything else.
4. **Release process** (E14.S4 pipeline): on a tag, `CREATOR_DEFAULT_SERVER=https://<host>
   CREATOR_SIGNING_KEY=<key file> CREATOR_SIGNING_KEY_PASSWORD_FILE=<password file>
   cli/release/build-local.sh <out>` (it builds with GoReleaser, writes and signs `SHA256SUMS`,
   and verifies the signature), then upload `<out>` to the volume or bucket mounted as
   `PATHCREATORS_CREATOR_RELEASE_DIR`, and bump `PATHCREATORS_CREATOR_RELEASE_VERSION`.
5. **Download host.** The API at `https://<host>/api/creator/…` over HTTPS (ingress TLS). A CDN
   in front is fine: the signature covers the files, the scripts come from the API.
6. Optional later: Apple notarisation / Windows code signing (`docs/vendor/code-signing.md`).
