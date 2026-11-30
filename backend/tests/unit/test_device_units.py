"""Builder-token helpers, the release folder and the install-script rendering (E06.S1)."""

from __future__ import annotations

import base64
import hashlib
import secrets
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from pydantic import SecretStr

from pathcreators.security.device import downloads
from pathcreators.security.device.settings import (
    DeviceAuthConfigError,
    DeviceAuthSettings,
    check_device_config,
)
from pathcreators.security.device.tokens import (
    USER_CODE_ALPHABET,
    display_user_code,
    looks_like_builder_token,
    new_builder_token,
    new_user_code,
    normalise_user_code,
    token_digest,
    user_code_digest,
)
from pathcreators.settings import Environment


def rsa_public_pem(bits: int = 3072) -> str:
    """A fresh signing key per run (only the public half is needed here)."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=bits)
    return (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )


PUBLIC_KEY = rsa_public_pem()


def test_builder_tokens_are_random_and_recognisable() -> None:
    tokens = {new_builder_token() for _ in range(100)}
    assert len(tokens) == 100
    assert all(looks_like_builder_token(t) for t in tokens)
    assert not looks_like_builder_token("pcb_short")
    assert not looks_like_builder_token("sk-ant-" + "x" * 40)
    assert not looks_like_builder_token(new_builder_token() + "x")


def test_hashes_are_keyed_and_separated_by_purpose() -> None:
    token = new_builder_token()
    pepper, other = secrets.token_bytes(32), secrets.token_bytes(32)
    assert token_digest(pepper, token) == token_digest(pepper, token)
    assert token_digest(pepper, token) != token_digest(other, token)
    assert token_digest(pepper, token) != hashlib.sha256(token.encode()).digest()
    assert token_digest(pepper, "BCDFGHJK") != user_code_digest(pepper, "BCDFGHJK")


def test_user_codes() -> None:
    code = new_user_code()
    assert len(code) == 8
    assert set(code) <= set(USER_CODE_ALPHABET)
    assert display_user_code("WDJBMJHT") == "WDJB-MJHT"
    assert normalise_user_code(" wdjb-mjht ") == "WDJBMJHT"
    assert normalise_user_code("WDJB MJHT") == "WDJBMJHT"
    assert normalise_user_code("WDJB-MJH") is None
    assert normalise_user_code("AEIO-UAEI") is None  # vowels are not in the alphabet
    assert normalise_user_code("WDJB-MJH1") is None


def test_pepper_is_required_outside_local() -> None:
    missing = DeviceAuthSettings(builder_token_pepper=None)
    short = DeviceAuthSettings(builder_token_pepper=SecretStr("short"))
    good = DeviceAuthSettings(
        builder_token_pepper=SecretStr(secrets.token_urlsafe(32)), creator_release_version="1.4.0"
    )
    for env in (Environment.STAGING, Environment.PRODUCTION):
        for settings in (missing, short):
            with pytest.raises(DeviceAuthConfigError, match="builder_token_pepper"):
                check_device_config(env, settings)
        check_device_config(env, good)
    check_device_config(Environment.LOCAL, missing)  # the device flow then answers 503
    assert missing.pepper() is None
    assert short.pepper() is None
    assert good.pepper() is not None
    assert "short" not in repr(short)


def test_production_pins_a_creator_release_number() -> None:
    """F-18: unpinned, fresh installs get whatever signed release the folder or channel holds,
    older ones included; a pin that isn't a release number defeats Creator's downgrade check."""
    pepper = SecretStr(secrets.token_urlsafe(32))
    unpinned = DeviceAuthSettings(builder_token_pepper=pepper)
    with pytest.raises(DeviceAuthConfigError, match="CREATOR_RELEASE_VERSION is not set"):
        check_device_config(Environment.PRODUCTION, unpinned)
    check_device_config(Environment.STAGING, unpinned)  # staging may follow channel.json
    for env in (Environment.STAGING, Environment.PRODUCTION):
        for bad in ("abc1234", "latest", "1.4"):
            settings = DeviceAuthSettings(builder_token_pepper=pepper, creator_release_version=bad)
            with pytest.raises(DeviceAuthConfigError, match="not a release number"):
                check_device_config(env, settings)
        for ok in ("1.4.0", "v1.4.0-rc.1", " 1.4.0+build.7 "):
            check_device_config(
                env, DeviceAuthSettings(builder_token_pepper=pepper, creator_release_version=ok)
            )
    check_device_config(Environment.LOCAL, DeviceAuthSettings(creator_release_version="abc1234"))


def release(tmp_path: Path, *, sums: str | None = None) -> Path:
    binary = b"\x7fELF fake creator"
    (tmp_path / "creator_linux_amd64").write_bytes(binary)
    (tmp_path / "creator_windows_arm64.exe").write_bytes(b"MZ fake")
    (tmp_path / "secret.txt").write_text("not part of the release")
    lines = [
        "version 0.1.0",
        f"{hashlib.sha256(binary).hexdigest()}  creator_linux_amd64",
        f"{hashlib.sha256(b'MZ fake').hexdigest()}  creator_windows_arm64.exe",
        f"{'0' * 64}  creator_0.1.0_linux_amd64.tar.gz",
    ]
    (tmp_path / "SHA256SUMS").write_text(sums if sums is not None else "\n".join(lines) + "\n")
    (tmp_path / "SHA256SUMS.sig").write_bytes(b"signature bytes")
    (tmp_path / "install.sh").write_text(
        f"BASE='{downloads.URL_PLACEHOLDER}' V='{downloads.VERSION_PLACEHOLDER}'\n"
        f"{downloads.PEM_PLACEHOLDER}\n"
    )
    (tmp_path / "install.ps1").write_text(
        f"BASE='{downloads.URL_PLACEHOLDER}' V='{downloads.VERSION_PLACEHOLDER}' "
        f"N='{downloads.MODULUS_PLACEHOLDER}' E='{downloads.EXPONENT_PLACEHOLDER}'\n"
    )
    return tmp_path


def test_release_serves_only_what_sha256sums_lists(tmp_path: Path) -> None:
    rel = downloads.load_release(release(tmp_path))
    assert rel is not None
    assert rel.version == "0.1.0"
    assert [(b.name, b.os, b.arch) for b in rel.binaries] == [
        ("creator_linux_amd64", "linux", "amd64"),
        ("creator_windows_arm64.exe", "windows", "arm64"),
    ]
    assert rel.path_of("creator_linux_amd64") == tmp_path / "creator_linux_amd64"
    assert rel.path_of("SHA256SUMS") is not None
    assert rel.path_of("SHA256SUMS.sig") is not None
    for name in ("secret.txt", "../secret.txt", "install.sh", ".hidden", ""):
        assert rel.path_of(name) is None, name
    # Listed but missing on disk.
    assert rel.path_of("creator_0.1.0_linux_amd64.tar.gz") is None


def test_incomplete_or_odd_releases_are_ignored(tmp_path: Path) -> None:
    assert downloads.load_release(None) is None
    assert downloads.load_release(tmp_path) is None
    folder = release(tmp_path)
    (folder / "SHA256SUMS.sig").unlink()
    assert downloads.load_release(folder) is None, "unsigned releases are not served"
    for bad in (
        "version 1\nnothex  creator_linux_amd64\n",
        f"version 1\n{'a' * 64}  ../etc/passwd\n",
        f"{'a' * 64}  creator_linux_amd64\n",  # no signed version line
    ):
        assert downloads.load_release(release(tmp_path, sums=bad)) is None


def test_scripts_get_the_address_version_and_trust_root(tmp_path: Path) -> None:
    rel = downloads.load_release(release(tmp_path))
    assert rel is not None
    key = downloads.load_signing_key(PUBLIC_KEY)
    assert key is not None
    assert key.bits == 3072
    sh = downloads.render_script(
        rel, "install.sh", base_url="https://pathcreators.example.org/", signing_key=PUBLIC_KEY
    )
    assert sh == f"BASE='https://pathcreators.example.org' V='0.1.0'\n{key.pem}\n"
    ps1 = downloads.render_script(rel, "install.ps1", base_url="http://x", signing_key=PUBLIC_KEY)
    loaded = serialization.load_pem_public_key(PUBLIC_KEY.encode())
    assert isinstance(loaded, rsa.RSAPublicKey)
    numbers = loaded.public_numbers()
    assert base64.b64decode(key.modulus_b64) == numbers.n.to_bytes(384, "big")
    assert base64.b64decode(key.exponent_b64) == (65537).to_bytes(3, "big")
    assert f"N='{key.modulus_b64}' E='{key.exponent_b64}'" in ps1
    # The same key as one line of base64 DER (handy in an environment variable).
    der = serialization.load_pem_public_key(PUBLIC_KEY.encode()).public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    assert downloads.load_signing_key(base64.b64encode(der).decode()) == key

    # No key, a short RSA key, a non-RSA key, garbage: refused.
    small = rsa_public_pem(2048)
    other = (
        ec.generate_private_key(ec.SECP256R1())
        .public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    for bad in (None, "", small, other, "not a key"):
        assert downloads.load_signing_key(bad) is None
        with pytest.raises(downloads.ScriptUnavailableError):
            downloads.render_script(rel, "install.sh", base_url="http://x", signing_key=bad)
    for base in ("http://x/'; rm -rf ~; '", "javascript:alert(1)", "http://x/$(id)"):
        with pytest.raises(downloads.ScriptUnavailableError):
            downloads.render_script(rel, "install.sh", base_url=base, signing_key=PUBLIC_KEY)
    with pytest.raises(downloads.ScriptUnavailableError):
        downloads.render_script(rel, "../SHA256SUMS", base_url="http://x", signing_key=PUBLIC_KEY)
    # A pinned version the folder doesn't hold (a stale or replayed release) is refused.
    with pytest.raises(downloads.ScriptUnavailableError, match=r"0\.2\.0"):
        downloads.render_script(
            rel, "install.sh", base_url="http://x", signing_key=PUBLIC_KEY, pinned_version="0.2.0"
        )
    assert "V='0.1.0'" in downloads.render_script(
        rel, "install.sh", base_url="http://x", signing_key=PUBLIC_KEY, pinned_version="0.1.0"
    )


def test_refusal_scripts_only_explain() -> None:
    sh = downloads.refusal_script("install.sh", "Not ready; it's 'quoted'")
    assert sh.startswith("#!/bin/sh\necho 'Not ready; its quoted' >&2\nexit 1")
    ps1 = downloads.refusal_script("install.ps1", "Not ready")
    assert ps1 == "throw 'Not ready'\n"
    assert "exit" not in ps1  # `exit` would close a window that ran `irm | iex`


def test_download_endpoints(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from pathcreators.app import create_app
    from pathcreators.settings import get_settings

    folder = release(tmp_path)
    monkeypatch.setenv("PATHCREATORS_CREATOR_RELEASE_DIR", str(folder))
    monkeypatch.setenv("PATHCREATORS_AUTH_PUBLIC_BASE_URL", "http://127.0.0.1:59345")
    get_settings.cache_clear()
    client = TestClient(create_app())

    # No public key configured: nothing is offered, and the scripts refuse.
    assert client.get("/api/creator/release").json()["available"] is False
    refused = client.get("/api/creator/install.sh")
    assert refused.status_code == 503
    assert refused.text.startswith("#!/bin/sh\necho")

    monkeypatch.setenv("PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY", PUBLIC_KEY)
    get_settings.cache_clear()
    info = client.get("/api/creator/release").json()
    base = "http://127.0.0.1:59345/api/creator"
    assert info["available"] is True
    assert info["version"] == "0.1.0"
    assert info["unix_command"] == f"curl -fsSL {base}/install.sh | sh"
    assert info["windows_command"] == f"irm {base}/install.ps1 | iex"
    assert [b["name"] for b in info["binaries"]] == [
        "creator_linux_amd64",
        "creator_windows_arm64.exe",
    ]

    script = client.get("/api/creator/install.sh")
    assert script.status_code == 200
    assert script.headers["content-type"].startswith("text/x-shellscript")
    assert script.text.startswith("BASE='http://127.0.0.1:59345' V='0.1.0'\n-----BEGIN PUBLIC KEY")
    assert info["signing_key_url"] == f"{base}/signing-key.pem"
    pem = client.get("/api/creator/signing-key.pem")
    assert pem.status_code == 200
    assert pem.text.startswith("-----BEGIN PUBLIC KEY-----")
    assert client.get("/api/creator/install.ps1").status_code == 200

    binary = client.get("/api/creator/download/creator_linux_amd64")
    assert binary.status_code == 200
    assert binary.content == (folder / "creator_linux_amd64").read_bytes()
    assert binary.headers["content-type"] == "application/octet-stream"
    assert client.get("/api/creator/download/SHA256SUMS").status_code == 200
    for name in ("secret.txt", "..%2FSHA256SUMS", "install.sh"):
        assert client.get(f"/api/creator/download/{name}").status_code == 404, name
