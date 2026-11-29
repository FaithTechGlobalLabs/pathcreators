"""A fake Google Vertex AI for Claude, plus a fake Google OAuth token endpoint (E06.S7).

* ``POST /token``: the service-account JWT-bearer grant google-auth uses. The assertion's RS256
  signature is **verified** with the service account's public key, then an access token is
  issued (``expires_in`` 3600).
* ``POST /v1/projects/{p}/locations/{r}/publishers/anthropic/models/{model}:rawPredict`` and
  ``…:streamRawPredict``: the Anthropic Messages API, model in the URL, body with
  ``anthropic_version: vertex-2023-10-16`` and no ``model``; ``…/count-tokens:rawPredict``
  takes the model in the body. Only tokens this fake issued are accepted.
* Errors use Google's shape ``{"error": {"code", "message", "status"}}``.

Modes (``state.mode``): ``ok``, ``exhausted`` (429 RESOURCE_EXHAUSTED), ``unavailable`` (503),
``denied`` (403 PERMISSION_DENIED).

    python -m tests.gateway.fakes.vertex_upstream --port 59662 --public-key PEM --log LOG
"""

from __future__ import annotations

import argparse
import json
import secrets
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from tests.gateway.fakes.anthropic_upstream import (
    FakeState,
    conversation_from_messages,
    full_message,
    stream_step,
)
from tests.gateway.fakes.scenario import next_step

VERTEX_VERSION = "vertex-2023-10-16"


def service_account_key(token_uri: str, project: str = "pc-test") -> tuple[str, str]:
    """A throwaway service-account JSON key (generated per run) and its public key PEM."""
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = private.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    public = (
        private.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    info = {
        "type": "service_account",
        "project_id": project,
        "private_key_id": secrets.token_hex(8),
        "private_key": pem,
        "client_email": f"pathcreators-gateway@{project}.iam.gserviceaccount.com",
        "client_id": str(secrets.randbelow(10**12)),
        "token_uri": token_uri,
    }
    return json.dumps(info), public


@dataclass
class VertexFake:
    public_key: str
    project: str = "pc-test"
    mode: str = "ok"
    tokens: set[str] = field(default_factory=set)
    grants: int = 0
    state: FakeState = field(default_factory=lambda: FakeState(name="vertex", key=None))


def _google_error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": status, "message": message, "status": code}}, status_code=status
    )


def create_app(fake: VertexFake, log: Path | None = None) -> FastAPI:
    app = FastAPI()
    app.state.fake = fake
    fake.state.log = log

    @app.post("/token")
    async def token(request: Request) -> Response:
        form = {k: v[0] for k, v in parse_qs((await request.body()).decode()).items()}
        if form.get("grant_type") != "urn:ietf:params:oauth:grant-type:jwt-bearer":
            return JSONResponse({"error": "unsupported_grant_type"}, status_code=400)
        try:
            claims = jwt.decode(
                str(form.get("assertion", "")),
                fake.public_key,
                algorithms=["RS256"],
                # google-auth addresses the assertion to Google's token endpoint even when it
                # posts it to the key's token_uri.
                audience=["https://oauth2.googleapis.com/token", str(request.url)],
            )
        except jwt.PyJWTError:
            return JSONResponse({"error": "invalid_grant"}, status_code=400)
        if "cloud-platform" not in str(claims.get("scope", "")):
            return JSONResponse({"error": "invalid_scope"}, status_code=400)
        access = "ya29.fake-" + secrets.token_urlsafe(24)
        fake.tokens.add(access)
        fake.grants += 1
        return JSONResponse({"access_token": access, "expires_in": 3600, "token_type": "Bearer"})

    @app.post("/v1/projects/{project}/locations/{region}/publishers/anthropic/models/{target}")
    async def predict(project: str, region: str, target: str, request: Request) -> Response:
        raw = await request.body()
        body: dict[str, Any] = json.loads(raw) if raw else {}
        model, _, action = target.rpartition(":")
        bearer = request.headers.get("authorization", "").removeprefix("Bearer ")
        fake.state.record(
            {
                "ts": time.time(),
                "upstream": fake.state.name,
                "project": project,
                "region": region,
                "model": model,
                "action": action,
                "authorized": bearer in fake.tokens,
                "body_keys": sorted(body),
                "anthropic_beta": request.headers.get("anthropic-beta"),
            },
            raw,
        )
        if bearer not in fake.tokens:
            return _google_error(401, "UNAUTHENTICATED", "Request had invalid credentials.")
        if fake.mode == "denied" or project != fake.project:
            return _google_error(403, "PERMISSION_DENIED", "Permission denied on resource.")
        if fake.mode == "exhausted":
            return _google_error(429, "RESOURCE_EXHAUSTED", "Quota exceeded.")
        if fake.mode == "unavailable":
            return _google_error(503, "UNAVAILABLE", "The service is currently unavailable.")
        if body.get("anthropic_version") != VERTEX_VERSION:
            return _google_error(400, "INVALID_ARGUMENT", "anthropic_version is required")
        if model == "count-tokens":
            if action != "rawPredict" or not body.get("model"):
                return _google_error(400, "INVALID_ARGUMENT", "count-tokens needs a model")
            return JSONResponse({"input_tokens": max(1, len(raw) // 4)})
        if "model" in body:
            return _google_error(400, "INVALID_ARGUMENT", "model goes in the URL")
        step = next_step(conversation_from_messages(body))
        msg_id = f"msg_vrtx_{uuid.uuid4().hex[:12]}"
        if action == "streamRawPredict":
            if not body.get("stream"):
                return _google_error(400, "INVALID_ARGUMENT", "streamRawPredict needs stream")
            return StreamingResponse(
                stream_step(fake.state, msg_id, model, step), media_type="text/event-stream"
            )
        if action == "rawPredict":
            return JSONResponse(full_message(msg_id, model, step))
        return _google_error(404, "NOT_FOUND", "unknown method")

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--name", default="vertex")
    parser.add_argument("--project", default="pc-test")
    parser.add_argument("--public-key", type=Path, required=True)
    parser.add_argument("--log", type=Path)
    args = parser.parse_args()
    fake = VertexFake(public_key=args.public_key.read_text(), project=args.project)
    fake.state.name = args.name
    uvicorn.run(create_app(fake, args.log), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
