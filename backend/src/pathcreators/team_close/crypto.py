"""Database copies are encrypted at rest (E13.S2): envelope encryption, streamed.

Each copy gets its own random 256-bit data key; the data key is sealed (AES-256-GCM) with the
``credentials_master_key`` (the org-credential store's key-encryption key, rotation included:
``credentials_master_key_previous`` still opens older copies). The copy itself is sealed in
1 MiB frames, each AES-256-GCM with its own nonce (a random prefix and the frame number), so
neither writing nor reading ever holds the whole copy in memory.

Every frame's associated data names the store key, the frame number and whether it is the
last frame, so a copy moved to another key, frames reordered or dropped, or a copy cut short
all fail to open. Nothing here logs or returns key material.

File layout::

    b"PCDUMP1\\n" | u32 header length | header JSON | frames...
    frame = u8 last (0/1) | u32 ciphertext length | ciphertext (plaintext + 16-byte tag)
"""

from __future__ import annotations

import base64
import json
import os
import struct
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from pathcreators.security.credentials.crypto import MasterKey, MasterKeyError
from pathcreators.security.credentials.settings import (
    MASTER_KEY_SECRET,
    PREVIOUS_KEY_SECRET,
    CredentialSettings,
)

MAGIC = b"PCDUMP1\n"
FRAME = 1024 * 1024
NONCE_PREFIX = 8
MAX_HEADER = 4096
_FRAME_HEAD = struct.Struct(">BI")


class DumpCryptoError(RuntimeError):
    """The copy couldn't be sealed or opened (wrong key, tampered or cut short)."""


def _frame_aad(name: str, index: int, last: bool) -> bytes:
    return f"pathcreators/dump/v1|{name}|{index}|{int(last)}".encode()


def _dek_aad(name: str, kid: str) -> bytes:
    return f"pathcreators/dump-dek/v1|{name}|{kid}".encode()


@dataclass(frozen=True, repr=False)
class DumpKeys:
    active: MasterKey
    previous: tuple[MasterKey, ...] = ()

    def __repr__(self) -> str:
        return f"DumpKeys(active={self.active.kid!r})"

    @classmethod
    def from_settings(cls, settings: CredentialSettings | None = None) -> DumpKeys:
        settings = settings or CredentialSettings()
        key = settings.credentials_master_key
        if key is None or not key.get_secret_value().strip():
            raise MasterKeyError(
                f"secret {MASTER_KEY_SECRET!r} is missing: database copies can't be encrypted "
                "or read (`just init-secrets` writes a local one)"
            )
        active = MasterKey.from_b64(key.get_secret_value(), secret_name=MASTER_KEY_SECRET)
        old = settings.credentials_master_key_previous
        previous = (
            (MasterKey.from_b64(old.get_secret_value(), secret_name=PREVIOUS_KEY_SECRET),)
            if old is not None and old.get_secret_value().strip()
            else ()
        )
        return cls(active, previous)

    def key_for(self, kid: str) -> MasterKey:
        for key in (self.active, *self.previous):
            if key.kid == kid:
                return key
        raise DumpCryptoError(f"this copy was sealed with master key {kid}, which isn't configured")

    # --- sealing (the worker) ----------------------------------------------------------------

    def seal_file(self, source: Path, target: Path, name: str) -> int:
        """Encrypt ``source`` into ``target`` for store key ``name``. Returns the plaintext
        size."""
        dek = AESGCM.generate_key(bit_length=256)
        dek_nonce = os.urandom(12)
        prefix = os.urandom(NONCE_PREFIX)
        header = json.dumps(
            {
                "kid": self.active.kid,
                "dek": base64.b64encode(
                    AESGCM(self.active.key).encrypt(dek_nonce, dek, _dek_aad(name, self.active.kid))
                ).decode(),
                "dek_nonce": base64.b64encode(dek_nonce).decode(),
                "prefix": base64.b64encode(prefix).decode(),
            }
        ).encode()
        aead = AESGCM(dek)
        size = 0
        with source.open("rb") as src, target.open("wb") as out:
            out.write(MAGIC + struct.pack(">I", len(header)) + header)
            index = 0
            chunk = src.read(FRAME)
            while True:
                following = src.read(FRAME) if chunk else b""
                last = not following
                sealed = aead.encrypt(
                    prefix + struct.pack(">I", index), chunk, _frame_aad(name, index, last)
                )
                out.write(_FRAME_HEAD.pack(int(last), len(sealed)) + sealed)
                size += len(chunk)
                if last:
                    break
                chunk, index = following, index + 1
        return size

    # --- opening (the API's download, the drop's check) ---------------------------------------

    def opener(self, name: str) -> Opener:
        return Opener(self, name)


@dataclass
class Opener:
    """Feed it the stored bytes in any chunks; it yields the plaintext. ``finish`` checks the
    copy ended with its last frame."""

    keys: DumpKeys
    name: str
    _buffer: bytearray = field(default_factory=bytearray)
    _aead: AESGCM | None = None
    _prefix: bytes = b""
    _index: int = 0
    _done: bool = False

    def feed(self, data: bytes) -> Iterator[bytes]:
        self._buffer += data
        if self._aead is None and not self._read_header():
            return
        while not self._done and len(self._buffer) >= _FRAME_HEAD.size:
            last, length = _FRAME_HEAD.unpack_from(self._buffer)
            if length > FRAME + 16 or last not in (0, 1):
                raise DumpCryptoError("the copy is damaged")
            if len(self._buffer) < _FRAME_HEAD.size + length:
                return
            sealed = bytes(self._buffer[_FRAME_HEAD.size : _FRAME_HEAD.size + length])
            del self._buffer[: _FRAME_HEAD.size + length]
            assert self._aead is not None  # noqa: S101 - header read
            try:
                plain = self._aead.decrypt(
                    self._prefix + struct.pack(">I", self._index),
                    sealed,
                    _frame_aad(self.name, self._index, bool(last)),
                )
            except (InvalidTag, ValueError):
                raise DumpCryptoError("the copy failed its integrity check") from None
            self._index += 1
            self._done = bool(last)
            yield plain

    def finish(self) -> None:
        if not self._done or self._buffer:
            raise DumpCryptoError("the copy is incomplete")

    def _read_header(self) -> bool:
        if len(self._buffer) < len(MAGIC) + 4:
            return False
        if bytes(self._buffer[: len(MAGIC)]) != MAGIC:
            raise DumpCryptoError("not an encrypted database copy")
        (length,) = struct.unpack_from(">I", self._buffer, len(MAGIC))
        if length > MAX_HEADER:
            raise DumpCryptoError("the copy is damaged")
        start = len(MAGIC) + 4
        if len(self._buffer) < start + length:
            return False
        try:
            header = json.loads(bytes(self._buffer[start : start + length]))
            kek = self.keys.key_for(str(header["kid"]))
            dek = AESGCM(kek.key).decrypt(
                base64.b64decode(header["dek_nonce"]),
                base64.b64decode(header["dek"]),
                _dek_aad(self.name, kek.kid),
            )
            self._prefix = base64.b64decode(header["prefix"])
            if len(self._prefix) != NONCE_PREFIX:
                raise DumpCryptoError("the copy is damaged")
        except InvalidTag:
            raise DumpCryptoError("the copy's data key failed its integrity check") from None
        except (KeyError, ValueError, TypeError):
            raise DumpCryptoError("the copy is damaged") from None
        del self._buffer[: start + length]
        self._aead = AESGCM(dek)
        return True
