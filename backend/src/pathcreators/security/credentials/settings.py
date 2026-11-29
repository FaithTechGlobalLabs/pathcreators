"""Settings for the org-credential store (the settings extension point)."""

from __future__ import annotations

from pydantic import SecretStr

from pathcreators.security.credentials.crypto import KeyRing, MasterKey, MasterKeyError
from pathcreators.settings import ModuleSettings

MASTER_KEY_SECRET = "credentials_master_key"  # noqa: S105 - a file name
PREVIOUS_KEY_SECRET = "credentials_master_key_previous"  # noqa: S105


class CredentialSettings(ModuleSettings):
    credentials_master_key: SecretStr | None = None
    """Secret file ``credentials_master_key``: 32 random bytes, base64. Seals new values."""
    credentials_master_key_previous: SecretStr | None = None
    """Secret file ``credentials_master_key_previous``: the key before the last rotation. Still
    opens values sealed with it until ``rewrap`` has run. Absent normally."""

    def keyring(self) -> KeyRing:
        """The configured keys. Raises ``MasterKeyError`` (naming the secret) if unusable."""
        if (
            self.credentials_master_key is None
            or not self.credentials_master_key.get_secret_value()
        ):
            raise MasterKeyError(
                f"secret {MASTER_KEY_SECRET!r} is missing: org credentials can't be stored or "
                "read (`just init-secrets` writes a local one)"
            )
        active = MasterKey.from_b64(
            self.credentials_master_key.get_secret_value(), secret_name=MASTER_KEY_SECRET
        )
        previous: tuple[MasterKey, ...] = ()
        old = self.credentials_master_key_previous
        if old is not None and old.get_secret_value().strip():
            previous = (
                MasterKey.from_b64(old.get_secret_value(), secret_name=PREVIOUS_KEY_SECRET),
            )
        return KeyRing(active, previous)
