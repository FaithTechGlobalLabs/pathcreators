#!/bin/sh
# Creator installer for macOS and Linux (PathCreators, E06.S1; INS-01, INS-09, NFR-03).
#
#   curl -fsSL @@PATHCREATORS_URL@@/api/creator/install.sh | sh
#
# What it does, and nothing else:
#   1. downloads SHA256SUMS and SHA256SUMS.sig from PathCreators and checks, with openssl, that
#      PathCreators' release key (pinned below) signed it (RSA, SHA-256), and that the signed
#      version line is the version this installer was made for, so an old release can't be
#      passed off as the current one;
#   2. downloads the creator binary for this computer and checks its SHA-256 against SHA256SUMS;
#   3. installs it as ~/.local/bin/creator (or $CREATOR_INSTALL_DIR/creator);
#   4. saves the PathCreators address in Creator's settings (creator config server);
#   5. if you are at a terminal, runs "creator login" so you can approve this computer.
# A tampered, damaged or out-of-date download fails the check and nothing is installed.
#
# Undo: "creator uninstall" (ends the sign-in, undoes what setup changed, and removes
# Creator's folders and the creator file).
#
# Settings (environment variables): CREATOR_INSTALL_DIR, PATHCREATORS_NO_LOGIN=1 (skip step 5).
# The PathCreators server fills in the address, the version and the key when it serves this file.

PC_DEFAULT_URL='@@PATHCREATORS_URL@@'
PC_VERSION='@@CREATOR_VERSION@@'

# Everything is inside main, so a half-downloaded script runs nothing.
main() {
  set -eu
  # Always the server that made this installer: PATHCREATORS_URL is ignored, so a copied
  # command line can't point Creator at another server (R-03). Creator refuses one anyway.
  server=${PC_DEFAULT_URL%/}
  install_dir=${CREATOR_INSTALL_DIR:-${HOME:?HOME is not set}/.local/bin}
  base="$server/api/creator/download"

  case $PC_VERSION in
    @@*) fail "this installer was not filled in by the server. Download it again from your team page." ;;
  esac
  command -v openssl >/dev/null 2>&1 ||
    fail "this computer has no openssl, which the installer needs to check the download's signature. Install OpenSSL (on Ubuntu: sudo apt install openssl), then run this again."
  detect_platform
  tmp=$(mktemp -d "${TMPDIR:-/tmp}/creator-install.XXXXXX")
  trap 'rm -rf "$tmp"' EXIT
  trap 'rm -rf "$tmp"; exit 130' INT TERM
  write_public_key "$tmp/release-key.pem"

  say "Creator installer (PathCreators)"
  say ""
  say "This will:"
  say "  - download Creator $PC_VERSION for $os_name ($arch) from $server"
  say "  - check PathCreators' signature on the checksum list, and the download's SHA-256 checksum"
  say "  - install it as $install_dir/creator"
  say "  - save the PathCreators address in Creator's settings"
  say "Nothing else on your computer changes."
  say ""

  fetch "$base/SHA256SUMS" "$tmp/SHA256SUMS"
  fetch "$base/SHA256SUMS.sig" "$tmp/SHA256SUMS.sig"
  if ! openssl dgst -sha256 -verify "$tmp/release-key.pem" -signature "$tmp/SHA256SUMS.sig" "$tmp/SHA256SUMS" >/dev/null 2>&1; then
    fail "the checksum list is not signed by PathCreators' release key, so the download can't be trusted. Nothing was installed. Please tell an organiser."
  fi
  signed_version=$(sed -n '1s/^version //p' "$tmp/SHA256SUMS" | tr -d '\r')
  if [ "$signed_version" != "$PC_VERSION" ]; then
    fail "the server sent Creator ${signed_version:-of no version} instead of $PC_VERSION (an old or replayed release). Nothing was installed. Please tell an organiser."
  fi
  say "Checked: the checksum list for Creator $PC_VERSION is signed by PathCreators."

  name="creator_${os}_${arch}"
  expected=$(awk -v n="$name" 'NR > 1 && ($2 == n || $2 == ("*" n)) { print $1; exit }' "$tmp/SHA256SUMS")
  [ -n "$expected" ] || fail "there is no Creator download for $os_name ($arch) yet. Please tell an organiser."
  fetch "$base/$name" "$tmp/creator"
  actual=$(sha256_of "$tmp/creator")
  if [ "$actual" != "$expected" ]; then
    fail "the download does not match its checksum, so it was damaged or tampered with. Nothing was installed. Try again; if it happens again, tell an organiser."
  fi
  say "Checked: the download matches its SHA-256 checksum."

  mkdir -p "$install_dir"
  chmod 755 "$tmp/creator"
  cp "$tmp/creator" "$install_dir/.creator.new.$$"
  mv -f "$install_dir/.creator.new.$$" "$install_dir/creator"
  "$install_dir/creator" config server "$server" >/dev/null
  say "Installed: $install_dir/creator"

  case ":${PATH:-}:" in
    *":$install_dir:"*) on_path=yes ;;
    *) on_path=no ;;
  esac
  say ""
  if [ "$on_path" = no ]; then
    say "To run creator by name, add this line to your shell's startup file (~/.zshrc or ~/.bashrc):"
    say "  export PATH=\"$install_dir:\$PATH\""
    say ""
  fi
  if [ -t 1 ] && [ -z "${PATHCREATORS_NO_LOGIN:-}" ]; then
    say "Now connect this computer to your team:"
    "$install_dir/creator" login || say "You can sign in later with: creator login"
  else
    say "Next: run \"creator login\" to connect this computer to your team."
  fi
}

# PathCreators' release signing key (RSA, SHA-256). Check it by hand at
# <server>/api/creator/signing-key.pem.
write_public_key() {
  cat >"$1" <<'PEM'
@@SIGNING_KEY_PEM@@
PEM
  grep -q 'BEGIN PUBLIC KEY' "$1" || fail "this installer has no signing key. Download it again from your team page."
}

say() { printf '%s\n' "$*"; }
fail() {
  printf 'Creator installer: %s\n' "$*" >&2
  exit 1
}

detect_platform() {
  case $(uname -s) in
    Darwin) os=darwin os_name=macOS ;;
    Linux) os=linux os_name=Linux ;;
    *) fail "this installer is for macOS and Linux. On Windows, use the PowerShell command from your team page." ;;
  esac
  case $(uname -m) in
    x86_64 | amd64) arch=amd64 ;;
    arm64 | aarch64) arch=arm64 ;;
    *) fail "Creator doesn't run on this processor ($(uname -m)) yet." ;;
  esac
  # An Intel shell on an Apple Silicon Mac (Rosetta) still gets the native build.
  if [ "$os" = darwin ] && [ "$arch" = amd64 ] && [ "$(sysctl -n hw.optional.arm64 2>/dev/null || echo 0)" = 1 ]; then
    arch=arm64
  fi
}

fetch() {
  case $1 in
    https://*) https_only=yes ;;
    http://127.0.0.1[:/]* | http://localhost[:/]*) https_only=no ;;
    *) fail "refusing to download over an insecure connection: $1" ;;
  esac
  if command -v curl >/dev/null 2>&1; then
    if [ "$https_only" = yes ]; then
      # --proto also applies to redirects: an https download can't be bounced to http.
      curl -fsSL --proto '=https' --tlsv1.2 -o "$2" "$1" || fail "couldn't download $1. Check your internet connection."
    else
      curl -fsSL -o "$2" "$1" || fail "couldn't download $1. Check your internet connection."
    fi
  elif command -v wget >/dev/null 2>&1; then
    if [ "$https_only" = yes ]; then
      # --https-only refuses http redirects too (GNU wget 1.17+).
      wget -q --https-only -O "$2" "$1" || fail "couldn't download $1 (or this wget can't refuse insecure redirects; install curl). Check your internet connection."
    else
      wget -q -O "$2" "$1" || fail "couldn't download $1. Check your internet connection."
    fi
  else
    fail "this computer has neither curl nor wget to download with."
  fi
}

sha256_of() {
  if command -v sha256sum >/dev/null 2>&1; then
    sha256sum "$1" | awk '{ print $1 }'
  elif command -v shasum >/dev/null 2>&1; then
    shasum -a 256 "$1" | awk '{ print $1 }'
  else
    openssl dgst -sha256 -r "$1" | awk '{ print $1 }'
  fi
}

main "$@"
