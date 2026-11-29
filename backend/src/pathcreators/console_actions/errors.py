"""The one error type the console actions raise; the API turns it into ``{code, message}``."""

from __future__ import annotations


class ConsoleActionError(Exception):
    """A request that can't be done. ``code`` and ``message`` go to the API as they are;
    ``fields`` (``{api_field: message}``) when the problem is about particular inputs."""

    def __init__(
        self,
        code: str,
        message: str,
        status: int = 409,
        fields: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status
        self.fields = fields or {}
