"""Your team's web app. Start here.

Run it on your laptop with:  python -m app.main   then open http://localhost:8080

Each address (like "/" or "/healthz") is handled in Handler.do_GET below. To add a page, add an
"elif self.path == ..." branch, or ask Claude Code to do it with you.
"""

from __future__ import annotations

import html
import logging
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import Template

from app.db import DatabaseNotConfigured, connect

log = logging.getLogger("app")
PAGE = Template((Path(__file__).parent / "page.html").read_text(encoding="utf-8"))


def count_visit() -> int:
    """Record one visit in the database and return how many there have been."""
    con = connect()
    try:
        con.run(
            "CREATE TABLE IF NOT EXISTS visits ("
            " id bigserial PRIMARY KEY, at timestamptz NOT NULL DEFAULT now())"
        )
        con.run("INSERT INTO visits DEFAULT VALUES")
        return int(con.run("SELECT count(*) FROM visits")[0][0])
    finally:
        con.close()


def home_page(team: str, visits: int | None, note: str = "") -> str:
    """The home page, with the visitor count if the database answered."""
    if visits is None:
        counter = note or "No database connected yet, so visits aren't counted."
    else:
        counter = f"This page has been visited {visits} times."
    return PAGE.substitute(team=html.escape(team), counter=html.escape(counter))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        if self.path == "/healthz":
            # The platform asks this to know your app is running. Keep it fast and simple.
            self.send("text/plain; charset=utf-8", "ok\n")
        elif self.path == "/":
            team = os.environ.get("TEAM_NAME", "our team")
            try:
                self.send("text/html; charset=utf-8", home_page(team, count_visit()))
            except DatabaseNotConfigured:
                self.send("text/html; charset=utf-8", home_page(team, None))
            except Exception:
                log.exception("the database didn't answer")
                page = home_page(team, None, "The database is unavailable right now.")
                self.send("text/html; charset=utf-8", page, status=503)
        else:
            self.send("text/plain; charset=utf-8", "Not found\n", status=404)

    def send(self, content_type: str, body: str, status: int = 200) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    port = int(os.environ.get("PORT", "8080"))
    log.info("listening on http://localhost:%d", port)
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
