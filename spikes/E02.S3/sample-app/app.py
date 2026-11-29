"""Hello app for the E02.S3 spike: a page that reads from the team's own database.

Reads DATABASE_URL (injected from the namespace Secret ``team-db``, GIT-08) and TEAM_NAME.
Stdlib HTTP server + pg8000 (pure Python), so the image stays small.
"""

import html
import os
import socket
import ssl
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

import pg8000.native


def connect(
    database: str | None = None, *, tls: bool = True, host: str | None = None
) -> pg8000.native.Connection:
    """Connect as DATABASE_URL says. sslmode=verify-full checks the server's certificate
    against sslrootcert and its hostname, as libpq does (pg8000 does not read these itself)."""
    url = urlparse(os.environ["DATABASE_URL"])
    query = {k: v[0] for k, v in parse_qs(url.query).items()}
    # pg8000 treats ssl_context=None as "try TLS without verifying"; be explicit instead.
    context: ssl.SSLContext | bool = False
    if tls and query.get("sslmode") in ("require", "verify-ca", "verify-full"):
        context = ssl.create_default_context(cafile=query.get("sslrootcert"))
        context.check_hostname = query["sslmode"] == "verify-full"
        if query["sslmode"] == "require":
            context.verify_mode = ssl.CERT_NONE
    return pg8000.native.Connection(
        user=unquote(url.username or ""),
        password=unquote(url.password or ""),
        host=host or url.hostname,
        port=url.port or 5432,
        database=database or url.path.lstrip("/"),
        ssl_context=context,
        timeout=5,
    )


def visit() -> tuple[int, str, str]:
    con = connect()
    try:
        con.run(
            "CREATE TABLE IF NOT EXISTS visits (id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now(), pod text)"
        )
        con.run("INSERT INTO visits (pod) VALUES (:pod)", pod=socket.gethostname())
        count = con.run("SELECT count(*) FROM visits")[0][0]
        db, user = con.run("SELECT current_database(), current_user")[0]
        return count, db, user
    finally:
        con.close()


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/healthz":
            self._send(200, "text/plain", "ok\n")
            return
        team = html.escape(os.environ.get("TEAM_NAME", "your team"))
        try:
            count, db, user = visit()
            body = (
                f"<!doctype html><title>Hello {team}</title>"
                f"<h1>Hello from {team}</h1>"
                f"<p>This page reads from its own database <code>{html.escape(db)}</code> "
                f"as <code>{html.escape(user)}</code>.</p>"
                f"<p>Visits recorded: <strong id=visits>{count}</strong></p>"
            )
            self._send(200, "text/html; charset=utf-8", body)
        except Exception as exc:
            self._send(503, "text/plain", f"database unavailable: {type(exc).__name__}: {exc}\n")

    def _send(self, status: int, ctype: str, body: str) -> None:
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"{self.address_string()} {fmt % args}", flush=True)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", int(os.environ.get("PORT", "8080"))), Handler).serve_forever()
