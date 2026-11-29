"""Database copies at rest (E13.S2): envelope encryption streamed in frames, the dump folder's
rules, the scrubbed pg_dump reasons, and the close policy's settings checks."""

from __future__ import annotations

import base64
import os
import stat
from pathlib import Path

import pytest
from pydantic import SecretStr, ValidationError

from pathcreators.close_policy import ClosePolicySettings
from pathcreators.security.credentials.crypto import MasterKey, MasterKeyError
from pathcreators.security.credentials.settings import CredentialSettings
from pathcreators.settings import Environment
from pathcreators.team_close import crypto
from pathcreators.team_close.crypto import DumpCryptoError, DumpKeys
from pathcreators.team_close.pgdump import scrubbed_reason
from pathcreators.team_close.settings import TeamCloseSettings
from pathcreators.team_close.storage import DumpStoreError, dump_dir, make_private_dirs

KEY = "11111111-1111-4111-8111-111111111111/22222222-2222-4222-8222-222222222222/x.dump"


def master() -> MasterKey:
    return MasterKey.from_b64(base64.b64encode(os.urandom(32)).decode(), secret_name="t")


def open_all(keys: DumpKeys, name: str, data: bytes, chunk: int = 7777) -> bytes:
    opener = keys.opener(name)
    out = b"".join(
        plain for i in range(0, len(data), chunk) for plain in opener.feed(data[i : i + chunk])
    )
    opener.finish()
    return out


@pytest.mark.parametrize("size", [0, 10, crypto.FRAME, crypto.FRAME * 2 + 123])
def test_round_trip_in_frames(tmp_path: Path, size: int) -> None:
    keys = DumpKeys(master())
    plain = tmp_path / "plain"
    plain.write_bytes(os.urandom(size))
    sealed = tmp_path / "sealed"
    assert keys.seal_file(plain, sealed, KEY) == size
    data = sealed.read_bytes()
    assert plain.read_bytes()[:16] not in data or size == 0
    assert open_all(keys, KEY, data) == plain.read_bytes()


def test_tampering_truncation_and_moving_are_refused(tmp_path: Path) -> None:
    keys = DumpKeys(master())
    plain = tmp_path / "plain"
    plain.write_bytes(os.urandom(crypto.FRAME + 5))
    sealed = tmp_path / "sealed"
    keys.seal_file(plain, sealed, KEY)
    data = sealed.read_bytes()
    flipped = bytearray(data)
    flipped[-3] ^= 1
    with pytest.raises(DumpCryptoError):
        open_all(keys, KEY, bytes(flipped))
    with pytest.raises(DumpCryptoError, match="incomplete"):
        open_all(keys, KEY, data[: len(data) - (5 + 16 + 5)])  # the last frame dropped
    with pytest.raises(DumpCryptoError):
        open_all(keys, KEY.replace("x.dump", "y.dump"), data)  # moved to another key
    with pytest.raises(DumpCryptoError, match="isn't configured"):
        open_all(DumpKeys(master()), KEY, data)  # another master key


def test_rotation_opens_copies_sealed_with_the_previous_key(tmp_path: Path) -> None:
    old, new = master(), master()
    plain = tmp_path / "plain"
    plain.write_bytes(b"copy")
    sealed = tmp_path / "sealed"
    DumpKeys(old).seal_file(plain, sealed, KEY)
    assert open_all(DumpKeys(new, (old,)), KEY, sealed.read_bytes()) == b"copy"


def test_keys_come_from_the_credentials_master_key() -> None:
    with pytest.raises(MasterKeyError, match="credentials_master_key"):
        DumpKeys.from_settings(CredentialSettings())
    value = base64.b64encode(os.urandom(32)).decode()
    keys = DumpKeys.from_settings(CredentialSettings(credentials_master_key=SecretStr(value)))
    assert keys.active.kid.startswith("kek-")
    assert value not in repr(keys)


def test_the_dump_folder_must_be_absolute_and_is_required_on_servers(tmp_path: Path) -> None:
    assert dump_dir(TeamCloseSettings(), Environment.TEST).is_absolute()
    for env in (Environment.STAGING, Environment.PRODUCTION):
        with pytest.raises(DumpStoreError, match="isn't set"):
            dump_dir(TeamCloseSettings(), env)
    with pytest.raises(DumpStoreError, match="absolute"):
        dump_dir(TeamCloseSettings(team_close_dump_dir="relative/dumps"), Environment.STAGING)
    given = tmp_path / "dumps"
    assert dump_dir(TeamCloseSettings(team_close_dump_dir=str(given)), Environment.PRODUCTION) == (
        given
    )


def test_folders_are_created_private(tmp_path: Path) -> None:
    old = os.umask(0o022)
    try:
        made = make_private_dirs(tmp_path / "a" / "b" / "c")
    finally:
        os.umask(old)
    for folder in (tmp_path / "a", tmp_path / "a" / "b", made):
        assert stat.S_IMODE(folder.stat().st_mode) == 0o700


def test_pg_dump_errors_are_reduced_to_a_fixed_reason() -> None:
    secret = b'pg_dump: error: connection to server at "10.0.0.5", port 5432 failed: FATAL:  '
    secret += b'password authentication failed for user "doadmin"'
    reason = scrubbed_reason(secret)
    assert reason == "the server refused the login"
    assert scrubbed_reason(b"something odd about table customers") == "unknown error"


def test_the_database_is_never_kept_shorter_than_the_app() -> None:
    with pytest.raises(ValidationError, match="at least close_policy_app_keep_days"):
        ClosePolicySettings(close_policy_app_keep_days=14, close_policy_database_keep_days=7)
    ClosePolicySettings(close_policy_app_keep_days=14, close_policy_database_keep_days=14)


def test_a_store_folder_others_can_read_is_refused(tmp_path: Path) -> None:
    from pathcreators.team_close.storage import LocalDumpStore

    open_folder = tmp_path / "open"
    open_folder.mkdir(mode=0o755)
    os.chmod(open_folder, 0o755)  # noqa: S103 - the unsafe case under test
    with pytest.raises(DumpStoreError, match="readable by others"):
        LocalDumpStore(open_folder)
    os.chmod(open_folder, 0o700)
    LocalDumpStore(open_folder)


def test_leftover_plaintext_is_cleaned_but_a_running_copy_is_not(tmp_path: Path) -> None:
    import time

    from pathcreators.team_close.storage import LocalDumpStore, staging_file

    store = LocalDumpStore(make_private_dirs(tmp_path / "dumps"))
    old, fresh = staging_file(store), staging_file(store)
    hour_ago = time.time() - 7200
    os.utime(old, (hour_ago, hour_ago))
    assert store.clean_staging() == 1
    assert not old.exists()
    assert fresh.exists()


def test_a_bad_nonce_prefix_is_a_crypto_error(tmp_path: Path) -> None:
    import json
    import struct

    keys = DumpKeys(master())
    plain, sealed = tmp_path / "p", tmp_path / "s"
    plain.write_bytes(b"x")
    keys.seal_file(plain, sealed, KEY)
    data = sealed.read_bytes()
    start = len(crypto.MAGIC) + 4
    (length,) = struct.unpack_from(">I", data, len(crypto.MAGIC))
    header = json.loads(data[start : start + length])
    header["prefix"] = base64.b64encode(b"short").decode()
    raw = json.dumps(header).encode()
    bad = crypto.MAGIC + struct.pack(">I", len(raw)) + raw + data[start + length :]
    with pytest.raises(DumpCryptoError):
        open_all(keys, KEY, bad)


async def test_a_dump_over_the_cap_is_stopped_while_it_runs(tmp_path: Path) -> None:
    import sys
    import time

    from pathcreators.team_close.pgdump import DumpTooLargeError, _run

    target = tmp_path / "big.dump"
    writer = (
        "import sys, time\n"
        "f = open(sys.argv[1], 'wb')\n"
        "while True:\n"
        "    f.write(b'0' * 65536); f.flush(); time.sleep(0.01)\n"
    )
    started = time.monotonic()
    with pytest.raises(DumpTooLargeError):
        await _run(
            [sys.executable, "-c", writer, str(target)],
            {"PATH": os.environ.get("PATH", "")},
            30,
            "pg_dump",
            output=target,
            max_bytes=256 * 1024,
        )
    assert time.monotonic() - started < 10  # stopped long before the timeout


async def test_a_cancelled_dump_kills_pg_dump(tmp_path: Path) -> None:
    import asyncio
    import sys

    from pathcreators.team_close.pgdump import _run

    pid_file = tmp_path / "pid"
    sleeper = (
        f"import os, time; open({str(pid_file)!r}, 'w').write(str(os.getpid())); time.sleep(60)"
    )
    task = asyncio.create_task(
        _run([sys.executable, "-c", sleeper], {"PATH": os.environ.get("PATH", "")}, 60, "pg_dump")
    )
    for _ in range(100):
        if pid_file.exists() and pid_file.read_text():
            break
        await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    pid = int(pid_file.read_text())
    await asyncio.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)  # gone
