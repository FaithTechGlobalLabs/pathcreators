"""Encrypted org-credential store (zone be-credentials, NFR-01, implementation-plan §3).

Upstream API keys and other organisation secrets are sealed with envelope encryption
(AES-256-GCM data keys, wrapped by the ``credentials_master_key``) and stored in Postgres.
The admin API (``/api/admin/credentials``) and the console panel are write-only: values go in,
names and versions come out. Only server-side code opens a value::

    from pathcreators.security.credentials import CredentialStore, CredentialSettings
    from pathcreators.settings import get_settings

    store = CredentialStore(get_settings(CredentialSettings).keyring())
    key = await store.reveal(db, credential_id)    # SecretStr; never log or return it

See ``crypto.py`` for the scheme and master-key rotation, ``cli.py`` for operator commands.
"""

from pathcreators.security.credentials.crypto import (
    CredentialUnreadableError,
    KeyRing,
    MasterKey,
    MasterKeyError,
)
from pathcreators.security.credentials.service import (
    CredentialError,
    CredentialInUseError,
    CredentialNameTakenError,
    CredentialNotFoundError,
    CredentialRetiredError,
    CredentialStore,
)
from pathcreators.security.credentials.settings import CredentialSettings

__all__ = [
    "CredentialError",
    "CredentialInUseError",
    "CredentialNameTakenError",
    "CredentialNotFoundError",
    "CredentialRetiredError",
    "CredentialSettings",
    "CredentialStore",
    "CredentialUnreadableError",
    "KeyRing",
    "MasterKey",
    "MasterKeyError",
]
