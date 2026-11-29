"""Envelope encryption for org credentials (E06.S2.T1, NFR-01)."""

from __future__ import annotations

import base64
import os
import uuid
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic import SecretStr

from pathcreators.security.credentials.crypto import (
    CredentialUnreadableError,
    KeyRing,
    MasterKey,
    MasterKeyError,
    key_id,
)
from pathcreators.security.credentials.service import CredentialError, validate_value
from pathcreators.security.credentials.settings import CredentialSettings

PLAIN = "sk-ant-test-" + os.urandom(12).hex()


def new_key() -> MasterKey:
    return MasterKey.from_b64(base64.b64encode(os.urandom(32)).decode(), secret_name="test")


def test_round_trip_and_nothing_readable_in_the_sealed_bytes() -> None:
    ring = KeyRing(new_key())
    cid = uuid.uuid4()
    sealed = ring.seal(PLAIN, credential_id=cid, version=1)
    stored = sealed.ciphertext + sealed.nonce + sealed.wrapped_dek + sealed.dek_nonce
    assert PLAIN.encode() not in stored
    assert sealed.kek_id == ring.active.kid
    assert ring.open(sealed, credential_id=cid, version=1) == PLAIN
    # two seals of the same value differ (fresh data key and nonces)
    again = ring.seal(PLAIN, credential_id=cid, version=1)
    assert again.ciphertext != sealed.ciphertext
    assert again.wrapped_dek != sealed.wrapped_dek


def test_sealed_value_is_bound_to_its_row_and_version() -> None:
    ring = KeyRing(new_key())
    cid = uuid.uuid4()
    sealed = ring.seal(PLAIN, credential_id=cid, version=2)
    with pytest.raises(CredentialUnreadableError):
        ring.open(sealed, credential_id=uuid.uuid4(), version=2)  # copied onto another row
    with pytest.raises(CredentialUnreadableError):
        ring.open(sealed, credential_id=cid, version=1)  # replayed as an older version


def test_tampering_is_detected() -> None:
    ring = KeyRing(new_key())
    cid = uuid.uuid4()
    sealed = ring.seal(PLAIN, credential_id=cid, version=1)
    flipped = bytes([sealed.ciphertext[0] ^ 1]) + sealed.ciphertext[1:]
    with pytest.raises(CredentialUnreadableError, match="integrity"):
        ring.open(replace(sealed, ciphertext=flipped), credential_id=cid, version=1)
    bad_dek = bytes([sealed.wrapped_dek[0] ^ 1]) + sealed.wrapped_dek[1:]
    with pytest.raises(CredentialUnreadableError, match="data key"):
        ring.open(replace(sealed, wrapped_dek=bad_dek), credential_id=cid, version=1)


def test_master_key_rotation_with_rewrap() -> None:
    old, new = new_key(), new_key()
    cid = uuid.uuid4()
    sealed = KeyRing(old).seal(PLAIN, credential_id=cid, version=1)
    with pytest.raises(CredentialUnreadableError, match="not configured"):
        KeyRing(new).open(sealed, credential_id=cid, version=1)
    rotating = KeyRing(new, (old,))
    assert rotating.open(sealed, credential_id=cid, version=1) == PLAIN
    rewrapped = rotating.rewrap(sealed, credential_id=cid, version=1)
    assert rewrapped.kek_id == new.kid
    assert rewrapped.ciphertext == sealed.ciphertext  # the value itself was never re-encrypted
    assert KeyRing(new).open(rewrapped, credential_id=cid, version=1) == PLAIN
    assert rotating.rewrap(rewrapped, credential_id=cid, version=1) is rewrapped


def test_key_ids_are_stable_and_reveal_nothing() -> None:
    key = new_key()
    assert key.kid == key_id(key.key)
    assert key.kid.startswith("kek-")
    assert key.key.hex() not in key.kid
    assert base64.b64encode(key.key).decode() not in repr(key)
    assert base64.b64encode(key.key).decode() not in repr(KeyRing(key))


def test_settings_build_the_keyring_and_name_the_secret_on_errors(isolated_settings: Path) -> None:
    with pytest.raises(MasterKeyError, match="credentials_master_key"):
        CredentialSettings().keyring()
    (isolated_settings / "credentials_master_key").write_text("not base64!!")
    with pytest.raises(MasterKeyError, match="not valid base64"):
        CredentialSettings().keyring()
    short = base64.b64encode(os.urandom(16)).decode()
    (isolated_settings / "credentials_master_key").write_text(short)
    with pytest.raises(MasterKeyError, match="32 bytes") as caught:
        CredentialSettings().keyring()
    assert short not in str(caught.value)
    good = base64.b64encode(os.urandom(32)).decode()
    old = base64.b64encode(os.urandom(32)).decode()
    (isolated_settings / "credentials_master_key").write_text(good + "\n")
    (isolated_settings / "credentials_master_key_previous").write_text(old)
    ring = CredentialSettings().keyring()
    assert ring.active.kid == key_id(base64.b64decode(good))
    assert ring.kids == {ring.active.kid, key_id(base64.b64decode(old))}


@pytest.mark.parametrize(
    ("value", "problem"),
    [("abc12", "too short"), ("x" * 9000, "longer than"), ("sk-ant-a\nb-cdefgh", "one line")],
)
def test_value_errors_never_contain_the_value(value: str, problem: str) -> None:
    with pytest.raises(CredentialError, match=problem) as caught:
        validate_value(SecretStr(value))
    assert value not in caught.value.message
    assert caught.value.field == "value"


def test_value_is_trimmed() -> None:
    assert validate_value(SecretStr(f"  {PLAIN}\n")) == PLAIN
