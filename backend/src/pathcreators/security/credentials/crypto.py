"""Envelope encryption for org credentials (implementation-plan §3, NFR-01).

Each stored value gets its own random 256-bit data key (DEK). The value is sealed with the
DEK (AES-256-GCM), and the DEK is sealed with the master key, the key-encryption key (KEK),
read from the ``credentials_master_key`` secret file. Only sealed bytes reach the database.

* **Bound to its row.** Both seals carry associated data naming the credential id and
  version, so a ciphertext copied onto another row (or an older version) fails to open.
* **Rotation-friendly.** Every sealed value records the id of the KEK that wrapped its DEK
  (``kek_id``, derived from the key, so there is nothing extra to configure). To rotate the
  master key (same steps locally and in the ``pathcreators-app`` Secret):

  1. put the current key in ``credentials_master_key_previous`` and a new one in
     ``credentials_master_key``;
  2. **restart the api and the gateway** (``kubectl rollout restart``): each process reads its
     keys once at start-up, so until then it can't open values sealed with the new key;
  3. run ``python -m pathcreators.security.credentials rewrap`` (re-seals only the data keys;
     values are never decrypted to disk or logged);
  4. remove ``credentials_master_key_previous`` and restart both again.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import os
import uuid
from dataclasses import dataclass

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

KEY_BYTES = 32
NONCE_BYTES = 12
_KID_DOMAIN = b"pathcreators/credentials/kek-id/v1\0"


class MasterKeyError(RuntimeError):
    """The master key is missing or malformed. The message names the secret, never a value."""


class CredentialUnreadableError(RuntimeError):
    """A sealed value could not be opened: wrong or unknown master key, or tampered bytes."""


@dataclass(frozen=True, repr=False)
class MasterKey:
    """One key-encryption key and its id. ``repr`` never shows the key."""

    kid: str
    key: bytes

    def __repr__(self) -> str:
        return f"MasterKey(kid={self.kid!r})"

    @classmethod
    def from_b64(cls, encoded: str, *, secret_name: str) -> MasterKey:
        try:
            key = base64.b64decode(encoded.strip(), validate=True)
        except (binascii.Error, ValueError):
            raise MasterKeyError(
                f"secret {secret_name!r} is not valid base64 (expected 32 random bytes, "
                "base64-encoded; `just init-secrets` writes one locally)"
            ) from None
        if len(key) != KEY_BYTES:
            raise MasterKeyError(
                f"secret {secret_name!r} must decode to {KEY_BYTES} bytes, not {len(key)}"
            )
        return cls(kid=key_id(key), key=key)


def key_id(key: bytes) -> str:
    """A short, stable, non-secret id for a master key (a domain-separated SHA-256 prefix)."""
    return "kek-" + hashlib.sha256(_KID_DOMAIN + key).hexdigest()[:16]


@dataclass(frozen=True, repr=False)
class SealedValue:
    """What the database stores for one credential version."""

    ciphertext: bytes
    nonce: bytes
    wrapped_dek: bytes
    dek_nonce: bytes
    kek_id: str

    def __repr__(self) -> str:
        return f"SealedValue(kek_id={self.kek_id!r}, bytes={len(self.ciphertext)})"


def _value_aad(credential_id: uuid.UUID, version: int) -> bytes:
    return f"pathcreators/credential/v1|{credential_id}|{version}".encode()


def _dek_aad(credential_id: uuid.UUID, version: int, kid: str) -> bytes:
    return f"pathcreators/dek/v1|{credential_id}|{version}|{kid}".encode()


class KeyRing:
    """The active master key plus older ones still accepted for opening (rotation)."""

    def __init__(self, active: MasterKey, previous: tuple[MasterKey, ...] = ()) -> None:
        self.active = active
        self._by_kid = {k.kid: k for k in (*previous, active)}

    def __repr__(self) -> str:
        return f"KeyRing(active={self.active.kid!r}, known={sorted(self._by_kid)!r})"

    @property
    def kids(self) -> frozenset[str]:
        return frozenset(self._by_kid)

    def seal(self, plaintext: str, *, credential_id: uuid.UUID, version: int) -> SealedValue:
        dek = AESGCM.generate_key(bit_length=256)
        nonce = os.urandom(NONCE_BYTES)
        ciphertext = AESGCM(dek).encrypt(
            nonce, plaintext.encode(), _value_aad(credential_id, version)
        )
        return SealedValue(
            ciphertext=ciphertext,
            nonce=nonce,
            kek_id=self.active.kid,
            **self._wrap(dek, credential_id, version),
        )

    def open(self, sealed: SealedValue, *, credential_id: uuid.UUID, version: int) -> str:
        dek = self._unwrap(sealed, credential_id, version)
        try:
            plain = AESGCM(dek).decrypt(
                sealed.nonce, sealed.ciphertext, _value_aad(credential_id, version)
            )
        except InvalidTag:
            raise CredentialUnreadableError(
                f"credential {credential_id} v{version}: the stored value failed its "
                "integrity check"
            ) from None
        return plain.decode()

    def rewrap(self, sealed: SealedValue, *, credential_id: uuid.UUID, version: int) -> SealedValue:
        """Re-seal the data key under the active master key. The value stays sealed."""
        if sealed.kek_id == self.active.kid:
            return sealed
        dek = self._unwrap(sealed, credential_id, version)
        return SealedValue(
            ciphertext=sealed.ciphertext,
            nonce=sealed.nonce,
            kek_id=self.active.kid,
            **self._wrap(dek, credential_id, version),
        )

    def _wrap(self, dek: bytes, credential_id: uuid.UUID, version: int) -> dict[str, bytes]:
        dek_nonce = os.urandom(NONCE_BYTES)
        wrapped = AESGCM(self.active.key).encrypt(
            dek_nonce, dek, _dek_aad(credential_id, version, self.active.kid)
        )
        return {"wrapped_dek": wrapped, "dek_nonce": dek_nonce}

    def _unwrap(self, sealed: SealedValue, credential_id: uuid.UUID, version: int) -> bytes:
        kek = self._by_kid.get(sealed.kek_id)
        if kek is None:
            raise CredentialUnreadableError(
                f"credential {credential_id} v{version} is sealed with master key "
                f"{sealed.kek_id}, which is not configured (set credentials_master_key_previous "
                "to that key, then run the rewrap command)"
            )
        try:
            return AESGCM(kek.key).decrypt(
                sealed.dek_nonce, sealed.wrapped_dek, _dek_aad(credential_id, version, kek.kid)
            )
        except InvalidTag:
            raise CredentialUnreadableError(
                f"credential {credential_id} v{version}: its data key failed the integrity check"
            ) from None
