"""The fake Anthropic upstream (``tests.gateway.fakes.anthropic_upstream``) that also keeps every
request body, for the E06.S6 Creator demo: it shows what reached the model (the FaithTech
output style in the system prompt, the welcome hook's context, the ``/faithtech:status``
block). Bodies hold only fake, generated values; the log is a test artefact in a temp folder.

    python -m tests.fakes.creator_upstream --port P --key-file KEYFILE --log LOG --bodies BODIES
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint

from tests.gateway.fakes.anthropic_upstream import create_app


def main() -> None:
    import uvicorn

    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--log", type=Path)
    parser.add_argument("--bodies", type=Path, required=True)
    args = parser.parse_args()
    app = create_app("creator-demo", args.key_file.read_text().strip(), args.log)
    bodies: Path = args.bodies

    async def keep(request: Request, call_next: RequestResponseEndpoint) -> Response:
        if request.url.path == "/v1/messages":
            raw = await request.body()
            with bodies.open("a") as fh:
                fh.write(json.dumps(json.loads(raw)) + "\n")
        return await call_next(request)

    app.add_middleware(BaseHTTPMiddleware, dispatch=keep)
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
