"""The message every transport sends."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EmailMessage:
    """One plain-text email with an optional HTML alternative, to one recipient."""

    to: str
    subject: str
    text: str
    html: str | None = None
