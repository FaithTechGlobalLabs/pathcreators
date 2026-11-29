"""The release pipeline's storage root (E14.S4): one folder per version and a ``channel.json``
pointer written last. The API serves the pinned version, else the pointed-at one, and an upload
that stopped halfway leaves the previous version served."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from pathcreators.creator_session.plugins import load_channel, pinned_bundle
from pathcreators.security.device import downloads

PUBLIC_KEY = (
    rsa.generate_private_key(public_exponent=65537, key_size=3072)
    .public_key()
    .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    .decode()
)


def version_folder(root: Path, version: str, *, complete: bool = True) -> None:
    """``<root>/<version>/creator`` and ``/plugin``; incomplete = files but no checksum list
    yet, as an upload that stopped before its last files."""
    creator, plugin = root / version / "creator", root / version / "plugin"
    creator.mkdir(parents=True)
    plugin.mkdir(parents=True)
    binary = f"creator {version}".encode()
    (creator / "creator_linux_amd64").write_bytes(binary)
    (creator / "install.sh").write_text(
        "V='@@CREATOR_VERSION@@' @@PATHCREATORS_URL@@ @@SIGNING_KEY_PEM@@\n"
    )
    bundle = f"plugin {version}".encode()
    (plugin / f"faithtech-plugin_{version}.tar.gz").write_bytes(bundle)
    if complete:
        sha = hashlib.sha256(binary).hexdigest()
        (creator / "SHA256SUMS").write_text(f"version {version}\n{sha}  creator_linux_amd64\n")
        (creator / "SHA256SUMS.sig").write_bytes(b"sig")
        sha = hashlib.sha256(bundle).hexdigest()
        (plugin / "SHA256SUMS").write_text(
            f"version {version}\n{sha}  faithtech-plugin_{version}.tar.gz\n"
        )
        (plugin / "SHA256SUMS.sig").write_bytes(b"sig")


def point(root: Path, version: str) -> None:
    (root / "channel.json").write_text(json.dumps({"version": version}))


def test_a_plain_folder_is_served_as_it_is(tmp_path: Path) -> None:
    assert downloads.resolve_folder(tmp_path, "creator") == tmp_path
    assert downloads.resolve_folder(None, "creator") is None
    with pytest.raises(ValueError, match="kind"):
        downloads.resolve_folder(tmp_path, "secrets")


def test_the_pointer_picks_the_version_and_a_pin_overrides_it(tmp_path: Path) -> None:
    version_folder(tmp_path, "1.0.0")
    version_folder(tmp_path, "1.1.0")
    point(tmp_path, "1.1.0")
    assert downloads.resolve_folder(tmp_path, "creator") == tmp_path / "1.1.0" / "creator"
    assert downloads.resolve_folder(tmp_path, "plugin") == tmp_path / "1.1.0" / "plugin"
    assert downloads.resolve_folder(tmp_path, "creator", "1.0.0") == tmp_path / "1.0.0" / "creator"
    release = downloads.load_release(downloads.resolve_folder(tmp_path, "creator", " 1.0.0 "))
    assert release is not None
    assert release.version == "1.0.0"
    assert downloads.expected_version(release, "1.0.0") == "1.0.0"


@pytest.mark.parametrize(
    "pointer", ['{"version": "../../etc"}', '{"version": ""}', "not json", '["1.0.0"]', "{}"]
)
def test_a_bad_pointer_serves_nothing(tmp_path: Path, pointer: str) -> None:
    version_folder(tmp_path, "1.0.0")
    (tmp_path / "channel.json").write_text(pointer)
    assert downloads.resolve_folder(tmp_path, "creator") is None
    assert downloads.load_release(downloads.resolve_folder(tmp_path, "creator")) is None
    assert downloads.resolve_folder(tmp_path, "creator", "../x") is None


def test_a_pin_holds_the_plugin_channel_too_when_that_version_has_one(tmp_path: Path) -> None:
    version_folder(tmp_path, "1.0.0")
    version_folder(tmp_path, "1.1.0")
    point(tmp_path, "1.1.0")
    channel = load_channel(tmp_path, "1.0.0")
    assert channel is not None
    assert channel.version == "1.0.0"
    # A pinned version without a plugin folder: the plugin follows the pointer.
    (tmp_path / "0.9.0" / "creator").mkdir(parents=True)
    assert downloads.resolve_folder(tmp_path, "plugin", "0.9.0") == tmp_path / "1.1.0" / "plugin"
    assert downloads.resolve_folder(tmp_path, "creator", "0.9.0") == tmp_path / "0.9.0" / "creator"


def test_a_failed_upload_leaves_the_channel_on_the_old_version(tmp_path: Path) -> None:
    version_folder(tmp_path, "1.0.0")
    point(tmp_path, "1.0.0")
    # 1.1.0 stopped halfway: its files are there, its checksum lists and the pointer are not.
    version_folder(tmp_path, "1.1.0", complete=False)
    release = downloads.load_release(downloads.resolve_folder(tmp_path, "creator"))
    assert release is not None
    assert release.version == "1.0.0"
    channel = load_channel(tmp_path)
    assert channel is not None
    assert channel.version == "1.0.0"
    bundle = pinned_bundle(channel, None)
    assert bundle is not None
    assert bundle.name == "faithtech-plugin_1.0.0.tar.gz"


def test_one_pointer_moves_creator_and_the_plugin_together(tmp_path: Path) -> None:
    version_folder(tmp_path, "1.0.0")
    version_folder(tmp_path, "1.1.0")
    point(tmp_path, "1.0.0")
    point(tmp_path, "1.1.0")
    release = downloads.load_release(downloads.resolve_folder(tmp_path, "creator"))
    channel = load_channel(tmp_path)
    assert release is not None
    assert channel is not None
    assert (release.version, channel.version) == ("1.1.0", "1.1.0")


def test_endpoints_follow_the_pointer_and_the_pin(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from fastapi.testclient import TestClient

    from pathcreators.app import create_app
    from pathcreators.settings import get_settings

    version_folder(tmp_path, "1.0.0")
    version_folder(tmp_path, "1.1.0")
    point(tmp_path, "1.1.0")
    monkeypatch.setenv("PATHCREATORS_CREATOR_RELEASE_DIR", str(tmp_path))
    monkeypatch.setenv("PATHCREATORS_CREATOR_SIGNING_PUBLIC_KEY", PUBLIC_KEY)
    monkeypatch.setenv("PATHCREATORS_AUTH_PUBLIC_BASE_URL", "http://127.0.0.1:59345")
    monkeypatch.delenv("PATHCREATORS_CREATOR_RELEASE_VERSION", raising=False)
    get_settings.cache_clear()
    client = TestClient(create_app())
    assert client.get("/api/creator/release").json()["version"] == "1.1.0"
    assert "V='1.1.0'" in client.get("/api/creator/install.sh").text
    binary = client.get("/api/creator/download/creator_linux_amd64")
    assert binary.content == b"creator 1.1.0"

    # Pinned: that version's folder, even though the pointer has moved on.
    monkeypatch.setenv("PATHCREATORS_CREATOR_RELEASE_VERSION", "1.0.0")
    get_settings.cache_clear()
    client = TestClient(create_app())
    assert client.get("/api/creator/release").json()["version"] == "1.0.0"
    assert client.get("/api/creator/download/creator_linux_amd64").content == b"creator 1.0.0"
    # The plugin channel follows the same pin.
    monkeypatch.setenv("PATHCREATORS_CREATOR_PLUGIN_DIR", str(tmp_path))
    get_settings.cache_clear()
    client = TestClient(create_app())
    sums = client.get("/api/creator/plugin/download/SHA256SUMS")
    assert sums.status_code == 200
    assert sums.text.startswith("version 1.0.0")
    get_settings.cache_clear()
