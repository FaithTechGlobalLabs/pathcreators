"""Real git repositories behind the fake: bare repos on disk, template generation, smart HTTP.

Repositories live at ``<root>/<owner>/<name>.git``. Git clients talk to them through
``git http-backend`` (the CGI program that ships with git), so ``git clone`` and
``git push`` against the fake behave exactly as against a real git server.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

_GIT_ENV = {
    "GIT_AUTHOR_NAME": "PathCreators",
    "GIT_AUTHOR_EMAIL": "pathcreators@users.noreply.localhost",
    "GIT_COMMITTER_NAME": "GitHub",
    "GIT_COMMITTER_EMAIL": "noreply@github.localhost",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_CONFIG_GLOBAL": os.devnull,
}


def _git(
    *args: str,
    cwd: Path | None = None,
    env: dict[str, str] | None = None,
    input: bytes | None = None,
) -> str:
    # Fixed program, arguments built by the fake itself: no shell, no untrusted input.
    out = subprocess.run(  # noqa: S603
        ["git", *args],  # noqa: S607
        cwd=cwd,
        env={**os.environ, **_GIT_ENV, **(env or {})},
        input=input,
        capture_output=True,
        check=True,
    )
    return out.stdout.decode().strip()


@dataclass
class CommitInfo:
    sha: str
    author: str
    email: str
    date: str
    parents: list[str]
    message: str


class GitStore:
    def __init__(self, root: Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def path(self, owner: str, name: str) -> Path:
        return self.root / owner.lower() / f"{name.lower()}.git"

    def init_bare(self, owner: str, name: str, default_branch: str = "main") -> Path:
        p = self.path(owner, name)
        p.parent.mkdir(parents=True, exist_ok=True)
        _git("init", "--bare", "--quiet", f"--initial-branch={default_branch}", str(p))
        # Pushes over smart HTTP are allowed; the fake's auth layer decides who may push.
        _git("config", "http.receivepack", "true", cwd=p)
        return p

    def import_directory(
        self, owner: str, name: str, src: Path, message: str, branch: str = "main"
    ) -> str:
        """Commit the files of ``src`` as the repo's history (used to seed the template repo)."""
        bare = self.path(owner, name)
        with tempfile.TemporaryDirectory(prefix="pc-fakegh-") as tmp:
            work = Path(tmp) / "w"
            shutil.copytree(
                src,
                work,
                ignore=shutil.ignore_patterns(".venv", "__pycache__", ".pytest_cache", ".git"),
            )
            _git("init", "--quiet", f"--initial-branch={branch}", cwd=work)
            _git("add", "-A", cwd=work)
            _git("commit", "--quiet", "-m", message, cwd=work)
            _git("push", "--quiet", str(bare), f"HEAD:refs/heads/{branch}", cwd=work)
            return _git("rev-parse", "HEAD", cwd=work)

    def generate_from_template(
        self, template: tuple[str, str], target: tuple[str, str], branch: str = "main"
    ) -> str:
        """What GitHub's "generate" does: one fresh commit with the template's tree, no history."""
        src = self.path(*template)
        dst = self.path(*target)
        _git(
            "fetch",
            "--quiet",
            "--no-tags",
            str(src),
            f"refs/heads/{branch}:refs/template/{branch}",
            cwd=dst,
        )
        tree = _git("rev-parse", f"refs/template/{branch}^{{tree}}", cwd=dst)
        sha = _git("commit-tree", tree, "-m", "Initial commit", cwd=dst)
        _git("update-ref", f"refs/heads/{branch}", sha, cwd=dst)
        _git("update-ref", "-d", f"refs/template/{branch}", cwd=dst)
        return sha

    def log(self, owner: str, name: str, limit: int = 30) -> list[CommitInfo]:
        p = self.path(owner, name)
        try:
            raw = _git(
                "log", f"-n{limit}", "--format=%H%x1f%an%x1f%ae%x1f%aI%x1f%P%x1f%s%x1e", cwd=p
            )
        except subprocess.CalledProcessError:
            return []  # no commits yet
        out = []
        for rec in filter(None, (r.strip() for r in raw.split("\x1e"))):
            sha, author, email, date, parents, msg = rec.split("\x1f")
            out.append(CommitInfo(sha, author, email, date, parents.split(), msg))
        return out

    def http_backend(
        self,
        *,
        method: str,
        path_info: str,
        query: str,
        content_type: str | None,
        content_encoding: str | None,
        body: bytes,
        remote_user: str,
    ) -> tuple[int, list[tuple[str, str]], bytes]:
        """Run ``git http-backend`` for one smart-HTTP request; returns status, headers, body."""
        env = {
            **os.environ,
            "GIT_PROJECT_ROOT": str(self.root),
            "GIT_HTTP_EXPORT_ALL": "1",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "REQUEST_METHOD": method,
            "PATH_INFO": path_info,
            "QUERY_STRING": query,
            "CONTENT_TYPE": content_type or "",
            "CONTENT_LENGTH": str(len(body)),
            "REMOTE_USER": remote_user,
            "REMOTE_ADDR": "127.0.0.1",
        }
        if content_encoding:
            env["HTTP_CONTENT_ENCODING"] = content_encoding
        proc = subprocess.run(
            ["git", "http-backend"],  # noqa: S607 - the git on PATH, as a developer runs it
            input=body,
            env=env,
            capture_output=True,
            check=False,
        )
        head, _, payload = proc.stdout.partition(b"\r\n\r\n")
        if not _:
            head, _, payload = proc.stdout.partition(b"\n\n")
        status = 200
        headers: list[tuple[str, str]] = []
        for line in head.decode("latin-1").splitlines():
            if not line.strip():
                continue
            key, _, value = line.partition(":")
            if key.lower() == "status":
                status = int(value.strip().split()[0])
            else:
                headers.append((key.strip(), value.strip()))
        return status, headers, payload
