"""The supported-device matrix (D-12, NFR-09), read from YAML configuration.

The shipped matrix is ``devices.yaml`` next to this file; ``PATHCREATORS_INTAKE_DEVICES_FILE``
replaces it. A broken file raises ``DeviceMatrixError`` naming the file and the problem; the API
loads the matrix at start-up, so a broken file stops it from starting. The matrix is read once
per path and cached (``load_matrix.cache_clear()`` re-reads it).

**Relative paths** in ``PATHCREATORS_INTAKE_DEVICES_FILE`` are resolved against the repository
root (the folder holding ``config/secrets.manifest.yaml``) of the checkout the code runs from,
never against the working directory. An installed package (a container image) has no checkout,
so there a relative path is refused: use an absolute path, such as a mounted ConfigMap file.
"""

from __future__ import annotations

import re
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import Self

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from pathcreators.domain.intake.models import DEVICE_ID_MAX_LENGTH
from pathcreators.domain.intake.settings import IntakeSettings
from pathcreators.settings import find_repo_root, get_settings

SHIPPED_MATRIX = Path(__file__).with_name("devices.yaml")
_ID = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


class DeviceMatrixError(RuntimeError):
    """The device matrix file is missing or invalid."""


class Support(StrEnum):
    SUPPORTED = "supported"
    UNSUPPORTED = "unsupported"
    UNKNOWN = "unknown"
    """We can't promise it works (an untested system, or the member isn't sure)."""


class DeviceFamily(StrEnum):
    MACOS = "macos"
    WINDOWS = "windows"
    LINUX = "linux"
    CHROMEOS = "chromeos"
    TABLET = "tablet"
    NONE = "none"
    UNKNOWN = "unknown"


class DeviceOption(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1, max_length=DEVICE_ID_MAX_LENGTH)
    label: str = Field(min_length=1, max_length=120)
    hint: str | None = Field(default=None, max_length=200)
    family: DeviceFamily
    support: Support
    message: str | None = Field(default=None, max_length=600)

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not _ID.match(self.id):
            raise ValueError(f"id {self.id!r} must be lower case letters, digits and dashes")
        if self.support != Support.SUPPORTED and not self.message:
            raise ValueError(
                f"option {self.id!r} is {self.support.value}, so it needs a message telling "
                "the member what to do"
            )
        return self


class DeviceMatrix(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    options: tuple[DeviceOption, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        seen: set[str] = set()
        for option in self.options:
            if option.id in seen:
                raise ValueError(f"option id {option.id!r} is used twice")
            seen.add(option.id)
        return self

    def find(self, option_id: str | None) -> DeviceOption | None:
        return next((o for o in self.options if o.id == option_id), None)


def parse_matrix(text: str, source: str) -> DeviceMatrix:
    try:
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        raise DeviceMatrixError(f"{source} isn't valid YAML: {exc}") from None
    try:
        return DeviceMatrix.model_validate(data)
    except ValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or '(top)'}: {e['msg']}" for e in exc.errors()
        )
        raise DeviceMatrixError(f"{source} isn't a valid device matrix: {problems}") from None


@lru_cache(maxsize=4)
def load_matrix(path: Path = SHIPPED_MATRIX) -> DeviceMatrix:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise DeviceMatrixError(f"Can't read the device matrix {path}: {exc.strerror}") from None
    return parse_matrix(text, str(path))


def resolve_matrix_path(configured: str | None, *, base: Path | None = None) -> Path:
    """Where the matrix is read from (module docstring, "Relative paths"). ``base`` replaces
    the repository root, for tests."""
    if not configured:
        return SHIPPED_MATRIX
    path = Path(configured).expanduser()
    if path.is_absolute():
        return path
    root = base if base is not None else find_repo_root(Path(__file__).parent)
    if root is None:
        raise DeviceMatrixError(
            f"PATHCREATORS_INTAKE_DEVICES_FILE is a relative path ({configured!r}), and there is "
            "no repository checkout to resolve it against. Use an absolute path."
        )
    return root / path


def device_matrix() -> DeviceMatrix:
    """The matrix in use: ``PATHCREATORS_INTAKE_DEVICES_FILE`` if set, else the shipped one."""
    configured = get_settings(IntakeSettings).intake_devices_file
    return load_matrix(resolve_matrix_path(configured))
