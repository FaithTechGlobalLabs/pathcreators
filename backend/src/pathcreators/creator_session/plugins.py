"""The signed FaithTech plugin channel (CRT-06, INS-09).

``creator-plugin/package.sh`` writes a folder like the Creator release folder:

* ``faithtech-plugin_<version>.tar.gz``: one bundle per version (older ones may stay, so an
  event can stay pinned to the version it started with);
* ``SHA256SUMS``: ``version <default>`` (the version packaged last), then ``sha256sum``
  lines for every bundle;
* ``SHA256SUMS.sig``: RSA PKCS#1 v1.5 / SHA-256 signature, by the Creator release key.

Creator checks the signature with the release key and the bundle against ``SHA256SUMS``
before it unpacks anything. Only files listed in ``SHA256SUMS`` (and the two checksum files)
are served.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from pathcreators.security.device.downloads import (
    SIGNATURE,
    SUMS,
    Release,
    load_release,
    resolve_folder,
)

BUNDLE = re.compile(r"^faithtech-plugin_([0-9A-Za-z][0-9A-Za-z.+_-]{0,63})\.tar\.gz$")


@dataclass(frozen=True)
class PluginBundle:
    version: str
    name: str
    sha256: str


def load_channel(folder: Path | None, pinned_release: str | None = None) -> Release | None:
    """The plugin channel in ``folder``, or ``None`` without a complete, signed one. A release
    storage root (``channel.json``) gives the channel of the pinned Creator release
    (``pinned_release``) when it has one, else of the version ``channel.json`` points at."""
    return load_release(resolve_folder(folder, "plugin", pinned_release))


def bundles(channel: Release) -> dict[str, PluginBundle]:
    """Every plugin bundle the channel lists, by version."""
    out: dict[str, PluginBundle] = {}
    for f in channel.files.values():
        match = BUNDLE.match(f.name)
        if match:
            out[match.group(1)] = PluginBundle(version=match.group(1), name=f.name, sha256=f.sha256)
    return out


def pinned_bundle(channel: Release | None, pinned: str | None) -> PluginBundle | None:
    """The bundle to install: the pinned version, else the channel's default (its signed
    version line). ``None`` when there is no channel or it doesn't hold that version."""
    if channel is None:
        return None
    return bundles(channel).get(pinned or channel.version)


def servable(channel: Release | None, name: str) -> Path | None:
    """The file to send for ``name``: a listed bundle or the checksum files."""
    if channel is None:
        return None
    if name not in (SUMS, SIGNATURE) and not BUNDLE.match(name):
        return None
    return channel.path_of(name)
