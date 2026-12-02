"""A fake of GitHub Actions' OIDC token service (``token.actions.githubusercontent.com``).

Keys are generated per instance and never written to disk. Tokens carry the claims GitHub's
carry (``repository``, ``repository_id``, ``sha``, ``ref``, ``run_id``…; numbers as strings,
like GitHub) and last 5 minutes.
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

import jwt
from cryptography.hazmat.primitives.asymmetric import rsa

TOKEN_SECONDS = 300


@dataclass(frozen=True)
class RunClaims:
    repository: str
    """``owner/name``."""
    repository_id: int
    sha: str
    run_id: int
    run_attempt: int = 1
    ref: str = "refs/heads/main"
    actor: str = "octo-pcdemo-x9"
    event_name: str = "push"

    def claims(self) -> dict[str, Any]:
        owner = self.repository.split("/", 1)[0]
        return {
            "sub": f"repo:{self.repository}:ref:{self.ref}",
            "repository": self.repository,
            "repository_id": str(self.repository_id),
            "repository_owner": owner,
            "repository_owner_id": "1",
            "sha": self.sha,
            "ref": self.ref,
            "ref_type": "branch",
            "run_id": str(self.run_id),
            "run_number": str(self.run_id),
            "run_attempt": str(self.run_attempt),
            "actor": self.actor,
            "event_name": self.event_name,
            "workflow": "deploy",
            "job_workflow_ref": f"{self.repository}/.github/workflows/deploy.yml@{self.ref}",
        }


@dataclass
class FakeActionsOidc:
    """Start with ``start()`` (a free port on 127.0.0.1), stop with ``stop()``."""

    port: int = 0
    _key: rsa.RSAPrivateKey = field(
        default_factory=lambda: rsa.generate_private_key(public_exponent=65537, key_size=2048)
    )
    kid: str = field(default_factory=lambda: secrets.token_hex(8))
    _runs: dict[str, RunClaims] = field(default_factory=dict)
    _server: ThreadingHTTPServer | None = None

    @property
    def issuer(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def jwks(self) -> dict[str, Any]:
        public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self._key.public_key()))
        return {"keys": [{**public, "kid": self.kid, "use": "sig", "alg": "RS256"}]}

    def sign(
        self, run: RunClaims, audience: str, *, issuer: str | None = None, **extra: Any
    ) -> str:
        """A token for ``run`` (tests also sign broken ones with ``extra``)."""
        now = int(time.time())
        payload = {
            **run.claims(),
            "iss": issuer or self.issuer,
            "aud": audience,
            "iat": now,
            "nbf": now,
            "exp": now + TOKEN_SECONDS,
            "jti": secrets.token_hex(8),
            **extra,
        }
        return jwt.encode(payload, self._key, algorithm="RS256", headers={"kid": self.kid})

    def register_run(self, run: RunClaims) -> tuple[str, str]:
        """``(ACTIONS_ID_TOKEN_REQUEST_URL, ACTIONS_ID_TOKEN_REQUEST_TOKEN)`` for one run."""
        request_token = secrets.token_urlsafe(24)
        self._runs[request_token] = run
        # GitHub's URL already has a query string; scripts append "&audience=…".
        return f"{self.issuer}/token?api-version=2.0", request_token

    def start(self) -> FakeActionsOidc:
        fake = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:  # quiet
                pass

            def _json(self, status: int, body: Any) -> None:
                data = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self) -> None:
                url = urlparse(self.path)
                if url.path == "/.well-known/jwks":
                    self._json(200, fake.jwks())
                    return
                if url.path == "/token":
                    auth = self.headers.get("Authorization", "")
                    run = fake._runs.get(auth.removeprefix("bearer ").removeprefix("Bearer "))
                    if run is None:
                        self._json(401, {"message": "bad request token"})
                        return
                    audience = parse_qs(url.query).get("audience", [""])[0]
                    self._json(200, {"value": fake.sign(run, audience), "count": 1})
                    return
                self._json(404, {"message": "not found"})

        self._server = ThreadingHTTPServer(("127.0.0.1", self.port), Handler)
        self.port = self._server.server_address[1]
        threading.Thread(target=self._server.serve_forever, daemon=True).start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
