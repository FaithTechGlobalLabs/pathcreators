"""The Creator release the download endpoint serves (INS-01, INS-09, NFR-03).

A release folder (``creator_release_dir``) holds what ``cli/release/build-local.sh`` (or the
release pipeline) produced:

* ``SHA256SUMS``: first line ``version <v>``, then ``<sha256>  <file name>`` per file, as
  ``sha256sum`` writes it. The version line is signed with the rest, so an old release can't
  be replayed as the current one;
* ``SHA256SUMS.sig``: an RSA PKCS#1 v1.5 / SHA-256 signature of ``SHA256SUMS``
  (``openssl dgst -sha256 -sign``);
* the files ``SHA256SUMS`` lists: the raw binaries ``creator_<os>_<arch>[.exe]`` (what the
  install scripts fetch) and the archives;
* ``install.sh`` and ``install.ps1``, with placeholders the server fills in: the PathCreators
  address, the expected version, and the signing public key (from configuration, so the
  release folder alone can't swap the trust root).

Only files listed in ``SHA256SUMS`` (plus the checksum file and its signature) are served, so
nothing else in the folder, and no path outside it, can be fetched.

The release pipeline (E14.S4, ``cli/release/pipeline.sh upload``) writes a *storage root*
instead: one folder per version, ``<v>/creator/`` (the release folder above) and ``<v>/plugin/``
(the FaithTech plugin channel), and a ``channel.json`` (``{"version": "<v>"}``) written last.
``resolve_folder`` serves the pinned version, else the one ``channel.json`` points at, so a
half-finished upload is never served and one pointer switches Creator and the plugin together.
"""

from __future__ import annotations

import base64
import binascii
import json
import re
from dataclasses import dataclass
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey

SUMS = "SHA256SUMS"
CHANNEL = "channel.json"
KINDS = ("creator", "plugin")
SIGNATURE = "SHA256SUMS.sig"
SCRIPTS = ("install.sh", "install.ps1")
MIN_KEY_BITS = 3072

URL_PLACEHOLDER = "@@PATHCREATORS_URL@@"
VERSION_PLACEHOLDER = "@@CREATOR_VERSION@@"
PEM_PLACEHOLDER = "@@SIGNING_KEY_PEM@@"
MODULUS_PLACEHOLDER = "@@SIGNING_KEY_MODULUS@@"
EXPONENT_PLACEHOLDER = "@@SIGNING_KEY_EXPONENT@@"
KEY_PLACEHOLDERS = {
    "install.sh": (PEM_PLACEHOLDER,),
    "install.ps1": (MODULUS_PLACEHOLDER, EXPONENT_PLACEHOLDER),
}

_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SUM_LINE = re.compile(r"^([0-9a-f]{64}) [ *]([^/\\]+)$")
_VERSION_LINE = re.compile(r"^version ([0-9A-Za-z][0-9A-Za-z.+_-]{0,63})$")
_VERSION = re.compile(r"^[0-9A-Za-z][0-9A-Za-z.+_-]{0,63}$")
_BINARY = re.compile(r"^creator_(darwin|linux|windows)_(amd64|arm64)(\.exe)?$")
_BASE_URL = re.compile(r"^https?://[A-Za-z0-9.\-]+(:[0-9]{1,5})?(/[A-Za-z0-9._~\-/]*)?$")


@dataclass(frozen=True)
class ReleaseFile:
    name: str
    sha256: str
    os: str | None
    arch: str | None

    @property
    def is_binary(self) -> bool:
        return self.os is not None


@dataclass(frozen=True)
class Release:
    folder: Path
    version: str
    files: dict[str, ReleaseFile]

    def path_of(self, name: str) -> Path | None:
        """The file to send for ``name``, or ``None`` if it isn't part of the release."""
        if not _NAME.match(name):
            return None
        if name not in self.files and name not in (SUMS, SIGNATURE):
            return None
        path = self.folder / name
        return path if path.is_file() else None

    @property
    def binaries(self) -> list[ReleaseFile]:
        return sorted((f for f in self.files.values() if f.is_binary), key=lambda f: f.name)


def parse_sums(text: str) -> tuple[str, dict[str, ReleaseFile]]:
    """The signed version and the files of a ``SHA256SUMS``."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    version_match = _VERSION_LINE.match(lines[0]) if lines else None
    if version_match is None:
        raise ValueError("SHA256SUMS must start with a 'version <v>' line")
    files: dict[str, ReleaseFile] = {}
    for line in lines[1:]:
        match = _SUM_LINE.match(line)
        if match is None or not _NAME.match(match.group(2)):
            raise ValueError("SHA256SUMS has a line that isn't '<sha256>  <file name>'")
        digest, name = match.groups()
        binary = _BINARY.match(name)
        files[name] = ReleaseFile(
            name=name,
            sha256=digest,
            os=binary.group(1) if binary else None,
            arch=binary.group(2) if binary else None,
        )
    return version_match.group(1), files


def channel_version(root: Path) -> str | None:
    """The version a storage root's ``channel.json`` points at, or ``None`` if it is unreadable."""
    try:
        data = json.loads((root / CHANNEL).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    version = data.get("version") if isinstance(data, dict) else None
    return version if isinstance(version, str) and _VERSION.match(version) else None


def resolve_folder(root: Path | None, kind: str, pinned: str | None = None) -> Path | None:
    """The folder to serve ``kind`` (``creator`` or ``plugin``) from.

    A storage root (it holds ``channel.json``) gives ``<root>/<version>/<kind>``. Creator: the
    pinned version if set (missing folder: nothing is served), else the one ``channel.json``
    points at. Plugin: the pinned Creator version's channel when that folder has one, so one
    pin holds both, else the pointed-at version. ``None`` if no usable version is found. Any
    other folder is served as it is (``build-local.sh``, ``package.sh``).
    """
    if kind not in KINDS:
        raise ValueError(f"unknown release kind {kind!r}")
    if root is None or not (root / CHANNEL).is_file():
        return root
    pin = pinned.strip() if pinned and pinned.strip() else None
    if pin is not None and not _VERSION.match(pin):
        return None
    if pin is not None and (kind == "creator" or (root / pin / kind).is_dir()):
        return root / pin / kind
    version = channel_version(root)
    return root / version / kind if version is not None else None


def load_release(folder: Path | None) -> Release | None:
    """The release in ``folder``, or ``None`` if there isn't a complete, signed one."""
    if folder is None or not (folder / SUMS).is_file() or not (folder / SIGNATURE).is_file():
        return None
    try:
        version, files = parse_sums((folder / SUMS).read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    return Release(folder=folder, version=version, files=files)


@dataclass(frozen=True)
class SigningKey:
    """The release signing key in the forms the scripts need."""

    pem: str
    modulus_b64: str
    exponent_b64: str
    bits: int


def load_signing_key(value: str | None) -> SigningKey | None:
    """The configured public key (PEM, or base64 DER on one line), or ``None`` if it is
    missing, not RSA, or shorter than 3072 bits."""
    if not value or not value.strip():
        return None
    text = value.strip()
    try:
        if "-----BEGIN" in text:
            key = serialization.load_pem_public_key(text.encode())
        else:
            key = serialization.load_der_public_key(base64.b64decode(text, validate=True))
    except (ValueError, TypeError, binascii.Error):
        return None
    if not isinstance(key, RSAPublicKey) or key.key_size < MIN_KEY_BITS:
        return None
    numbers = key.public_numbers()
    size = (key.key_size + 7) // 8
    e_size = (numbers.e.bit_length() + 7) // 8
    return SigningKey(
        pem=key.public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
        .decode()
        .strip(),
        modulus_b64=base64.b64encode(numbers.n.to_bytes(size, "big")).decode(),
        exponent_b64=base64.b64encode(numbers.e.to_bytes(e_size, "big")).decode(),
        bits=key.key_size,
    )


class ScriptUnavailableError(RuntimeError):
    """The script can't be served safely (no release, no key, version mismatch, odd URL)."""


def expected_version(release: Release, pinned: str | None) -> str:
    """The version the scripts must get: the pinned one, which the folder must hold."""
    if pinned and pinned.strip() != release.version:
        raise ScriptUnavailableError(
            f"the release folder holds {release.version!r} but creator_release_version is "
            f"{pinned.strip()!r}"
        )
    return release.version


def render_script(
    release: Release,
    name: str,
    *,
    base_url: str,
    signing_key: str | None,
    pinned_version: str | None = None,
) -> str:
    """``install.sh`` / ``install.ps1`` with the address, version and trust root filled in."""
    if name not in SCRIPTS:
        raise ScriptUnavailableError("unknown script")
    key = load_signing_key(signing_key)
    if key is None:
        raise ScriptUnavailableError(
            "creator_signing_public_key is not set, or not an RSA key of 3072 bits or more"
        )
    version = expected_version(release, pinned_version)
    base = base_url.rstrip("/")
    if not _BASE_URL.match(base):
        raise ScriptUnavailableError("the public base URL can't be put into a script safely")
    path = release.folder / name
    if not path.is_file():
        raise ScriptUnavailableError(f"{name} is missing from the release")
    template = path.read_text(encoding="utf-8")
    needed = (URL_PLACEHOLDER, VERSION_PLACEHOLDER, *KEY_PLACEHOLDERS[name])
    if any(p not in template for p in needed):
        raise ScriptUnavailableError(f"{name} lacks the placeholders the server fills in")
    return (
        template.replace(URL_PLACEHOLDER, base)
        .replace(VERSION_PLACEHOLDER, version)
        .replace(PEM_PLACEHOLDER, key.pem)
        .replace(MODULUS_PLACEHOLDER, key.modulus_b64)
        .replace(EXPONENT_PLACEHOLDER, key.exponent_b64)
    )


def refusal_script(name: str, message: str) -> str:
    """What to send instead when ``render_script`` can't: a script that only explains, in
    case someone pipes it into a shell without ``curl -f``."""
    safe = message.replace("'", "").replace('"', "")
    if name.endswith(".ps1"):
        # Never `exit` in a script run with `irm | iex`: it would close the PowerShell window.
        return f"throw '{safe}'\n"
    return f"#!/bin/sh\necho '{safe}' >&2\nexit 1\n"
