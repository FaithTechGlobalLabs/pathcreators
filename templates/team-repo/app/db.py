"""The connection to your team's database.

Your app finds the database in the environment variable DATABASE_URL. PathCreators sets it from
the Kubernetes Secret "team-db"; it is never written in this repository. It looks like:

    postgresql://<user>:<password>@<host>:5432/<database>?sslmode=verify-full&sslrootcert=/etc/team-db/ca.crt

"sslmode=verify-full" means: use an encrypted connection, and check the server's certificate
against the certificate authority in "sslrootcert" and its name against <host>. That way the app
can't be tricked into talking to someone else's server. Keep it that way.
"""

from __future__ import annotations

import os
import ssl
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse


class DatabaseNotConfigured(RuntimeError):
    """DATABASE_URL isn't set (normal on your laptop)."""


def ssl_context(sslmode: str | None, sslrootcert: str | None) -> ssl.SSLContext | None:
    """The TLS settings for an sslmode. None means "no encryption" (only for a database on your
    own laptop, sslmode=disable)."""
    if sslmode == "disable":
        return None
    if sslmode not in ("verify-full", "verify-ca"):
        # "prefer" or "require" would encrypt without checking who answers.
        raise ValueError("use sslmode=verify-full in DATABASE_URL (or disable for a local database)")
    context = ssl.create_default_context(cafile=sslrootcert)
    context.check_hostname = sslmode == "verify-full"
    return context


def connection_settings(url: str) -> dict[str, Any]:
    """What pg8000 needs, read from a DATABASE_URL."""
    parsed = urlparse(url)
    query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
    return {
        "user": unquote(parsed.username or ""),
        "password": unquote(parsed.password or ""),
        "host": parsed.hostname or "localhost",
        "port": parsed.port or 5432,
        "database": parsed.path.lstrip("/"),
        # pg8000 would try TLS *without* checking the certificate if this were left out, so
        # it is always passed explicitly.
        "ssl_context": ssl_context(query.get("sslmode"), query.get("sslrootcert")),
        "timeout": 5,
    }


def connect() -> Any:
    """A new connection to the team's database. Close it when you are done."""
    url = os.environ.get("DATABASE_URL")
    if not url:
        raise DatabaseNotConfigured("DATABASE_URL is not set")
    import pg8000.native  # imported here so the app starts without it on a laptop

    return pg8000.native.Connection(**connection_settings(url))
