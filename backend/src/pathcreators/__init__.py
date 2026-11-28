"""PathCreators backend: the api, worker and gateway processes share this package."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("pathcreators")
except PackageNotFoundError:  # pragma: no cover - running from a source tree without install
    __version__ = "0.0.0"
