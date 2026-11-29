"""A fake Amazon Bedrock Runtime for Claude (E06.S7), following the documented wire format.

* ``POST /model/{modelId}/invoke`` → the Anthropic message JSON;
* ``POST /model/{modelId}/invoke-with-response-stream`` → ``application/vnd.amazon.eventstream``
  frames, one per Anthropic event (``:event-type: chunk``, payload
  ``{"bytes": base64(event JSON)}``), the last one carrying
  ``amazon-bedrock-invocationMetrics``;
* ``POST /model/{modelId}/count-tokens`` → ``{"inputTokens": n}``.

Every request's **SigV4 signature is verified** by recomputing it with botocore from the
access key and secret this fake was given (or a Bedrock API key bearer token is checked).
The body must carry ``anthropic_version: bedrock-2023-05-31`` and no ``model``/``stream``.
Errors use Bedrock's shape: ``{"message"}`` plus ``x-amzn-ErrorType``.

Modes (``state.mode``): ``ok``, ``throttle`` (429), ``error500``, ``unavailable`` (503),
``exception_mid_stream`` (a ``throttlingException`` frame after a few events), ``denied``.

    python -m tests.gateway.fakes.bedrock_upstream --port 59661 --credential-file CRED --log LOG
"""

from __future__ import annotations

import argparse
import base64
import binascii
import hashlib
import json
import re
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest
from botocore.credentials import Credentials
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from pathcreators.gateway.providers.sse import SSEParser
from tests.gateway.fakes.anthropic_upstream import (
    FakeState,
    conversation_from_messages,
    full_message,
    stream_step,
)
from tests.gateway.fakes.scenario import next_step

_AUTH = re.compile(
    r"AWS4-HMAC-SHA256 Credential=(?P<key>[^/]+)/(?P<date>\d{8})/(?P<region>[^/]+)/"
    r"(?P<service>[^/]+)/aws4_request, SignedHeaders=(?P<signed>[^,]+), "
    r"Signature=(?P<sig>[0-9a-f]+)"
)


def frame(headers: dict[str, str], payload: bytes) -> bytes:
    """One AWS event-stream message (string headers only)."""
    encoded = b""
    for name, value in headers.items():
        n, v = name.encode(), value.encode()
        encoded += len(n).to_bytes(1, "big") + n + b"\x07" + len(v).to_bytes(2, "big") + v
    total = 12 + len(encoded) + len(payload) + 4
    prelude = total.to_bytes(4, "big") + len(encoded).to_bytes(4, "big")
    message = prelude + binascii.crc32(prelude).to_bytes(4, "big") + encoded + payload
    return message + binascii.crc32(message).to_bytes(4, "big")


def chunk_frame(event: dict[str, Any]) -> bytes:
    payload = json.dumps({"bytes": base64.b64encode(json.dumps(event).encode()).decode()})
    return frame(
        {":event-type": "chunk", ":content-type": "application/json", ":message-type": "event"},
        payload.encode(),
    )


def exception_frame(kind: str, message: str) -> bytes:
    return frame(
        {
            ":exception-type": kind,
            ":content-type": "application/json",
            ":message-type": "exception",
        },
        json.dumps({"message": message}).encode(),
    )


@dataclass
class BedrockFake:
    region: str = "us-east-1"
    access_key_id: str = ""
    secret_access_key: str = ""
    api_key: str | None = None
    mode: str = "ok"
    state: FakeState = field(default_factory=lambda: FakeState(name="bedrock", key=None))

    @classmethod
    def from_credential(cls, value: str, name: str, region: str = "us-east-1") -> BedrockFake:
        cred = json.loads(value)
        return cls(
            region=region,
            access_key_id=cred.get("access_key_id", ""),
            secret_access_key=cred.get("secret_access_key", ""),
            api_key=cred.get("api_key"),
            state=FakeState(name=name, key=None),
        )

    def signature_ok(self, request: Request, body: bytes) -> bool:
        auth = request.headers.get("authorization", "")
        if self.api_key is not None:
            return auth == f"Bearer {self.api_key}"
        found = _AUTH.match(auth)
        if not found or found["key"] != self.access_key_id or found["service"] != "bedrock":
            return False
        if found["region"] != self.region:
            return False
        signed = found["signed"].split(";")
        raw_path = request.scope.get("raw_path", b"").decode()
        url = f"http://{request.headers['host']}{raw_path}"
        aws = AWSRequest(
            method=request.method,
            url=url,
            data=body,
            headers={h: request.headers[h] for h in signed if h in request.headers},
        )
        aws.context["timestamp"] = request.headers.get("x-amz-date", "")
        signer = SigV4Auth(
            Credentials(self.access_key_id, self.secret_access_key), "bedrock", self.region
        )
        canonical = signer.canonical_request(aws)
        expected = signer.signature(signer.string_to_sign(aws, canonical), aws)
        return bool(expected == found["sig"])


def _error(status: int, kind: str, message: str) -> JSONResponse:
    return JSONResponse(
        {"message": message},
        status_code=status,
        headers={
            "x-amzn-ErrorType": f"{kind}:http://internal.amazon.com/coral/com.amazon.bedrock/"
        },
    )


async def bedrock_stream(
    state: FakeState, model: str, body: dict[str, Any], mode: str
) -> AsyncIterator[bytes]:
    step = next_step(conversation_from_messages(body))
    parser = SSEParser()
    sent = 0
    if mode == "exception_first":
        yield exception_frame("throttlingException", "Too many requests, slow down")
        return
    async for raw in stream_step(state, f"msg_bdrk_{uuid.uuid4().hex[:12]}", model, step):
        for event in parser.feed(raw):
            data = event.json()
            if data.get("type") == "message_stop":
                data["amazon-bedrock-invocationMetrics"] = {
                    "inputTokenCount": 100,
                    "outputTokenCount": 20,
                    "invocationLatency": 120,
                    "firstByteLatency": 40,
                }
            if mode == "exception_mid_stream" and sent == 4:
                yield exception_frame("throttlingException", "Too many requests, slow down")
                return
            yield chunk_frame(data)
            sent += 1


def create_app(fake: BedrockFake, log: Path | None = None) -> FastAPI:
    app = FastAPI()
    app.state.fake = fake
    fake.state.log = log

    async def read(request: Request, model_id: str, action: str) -> tuple[bytes, dict[str, Any]]:
        raw = await request.body()
        try:
            body = json.loads(raw)
        except ValueError:
            body = {}
        fake.state.record(
            {
                "ts": time.time(),
                "upstream": fake.state.name,
                "action": action,
                "model": model_id,
                "raw_path": request.scope.get("raw_path", b"").decode(),
                "signed": fake.signature_ok(request, raw),
                "body_keys": sorted(body) if isinstance(body, dict) else [],
                "anthropic_beta": body.get("anthropic_beta") if isinstance(body, dict) else None,
                "auth_sha256": hashlib.sha256(
                    request.headers.get("authorization", "").encode()
                ).hexdigest()[:16],
            },
            raw,
        )
        return raw, body if isinstance(body, dict) else {}

    def refused(raw_ok: bool, body: dict[str, Any]) -> Response | None:
        if not raw_ok or fake.mode == "denied":
            return _error(403, "UnrecognizedClientException", "The security token is invalid.")
        if fake.mode == "throttle":
            return _error(429, "ThrottlingException", "Too many requests, please wait.")
        if fake.mode == "error500":
            return _error(500, "InternalServerException", "Internal server error")
        if fake.mode == "unavailable":
            return _error(503, "ServiceUnavailableException", "Service unavailable")
        if body.get("anthropic_version") != "bedrock-2023-05-31":
            return _error(400, "ValidationException", "anthropic_version is required")
        if "model" in body or "stream" in body:
            return _error(400, "ValidationException", "extraneous key [model|stream]")
        return None

    @app.post("/model/{model_id}/invoke")
    async def invoke(model_id: str, request: Request) -> Response:
        raw, body = await read(request, model_id, "invoke")
        problem = refused(fake.signature_ok(request, raw), body)
        if problem is not None:
            return problem
        step = next_step(conversation_from_messages(body))
        message = full_message(f"msg_bdrk_{uuid.uuid4().hex[:12]}", model_id, step)
        return JSONResponse(message, headers={"x-amzn-RequestId": str(uuid.uuid4())})

    @app.post("/model/{model_id}/invoke-with-response-stream")
    async def invoke_stream(model_id: str, request: Request) -> Response:
        raw, body = await read(request, model_id, "invoke-with-response-stream")
        problem = refused(fake.signature_ok(request, raw), body)
        if problem is not None:
            return problem
        return StreamingResponse(
            bedrock_stream(fake.state, model_id, body, fake.mode),
            media_type="application/vnd.amazon.eventstream",
            headers={"x-amzn-RequestId": str(uuid.uuid4())},
        )

    @app.post("/model/{model_id}/count-tokens")
    async def count_tokens(model_id: str, request: Request) -> Response:
        raw, body = await read(request, model_id, "count-tokens")
        if not fake.signature_ok(request, raw) or fake.mode == "denied":
            return _error(403, "UnrecognizedClientException", "The security token is invalid.")
        if fake.mode in ("error500", "unavailable"):
            return _error(503, "ServiceUnavailableException", "Service unavailable")
        inner = ((body.get("input") or {}).get("invokeModel") or {}).get("body", "")
        return JSONResponse({"inputTokens": max(1, len(str(inner)) // 4)})

    return app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--name", default="bedrock")
    parser.add_argument("--region", default="us-east-1")
    parser.add_argument("--credential-file", type=Path, required=True)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--chunk-delay", type=float, default=0.0)
    args = parser.parse_args()
    fake = BedrockFake.from_credential(args.credential_file.read_text(), args.name, args.region)
    fake.state.chunk_delay = args.chunk_delay
    uvicorn.run(create_app(fake, args.log), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
