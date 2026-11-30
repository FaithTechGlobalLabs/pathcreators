"""The fake GitHub as a FastAPI app.

REST under /api/v3, git under /{owner}/{repo}.git, test controls under /_fake.
"""

from __future__ import annotations

import base64
import binascii
import html
import secrets
import threading
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import jwt
from fastapi import BackgroundTasks, FastAPI, Request, Response
from fastapi.responses import JSONResponse
from nacl.public import SealedBox

from tests.fakes.github.gitstore import GitStore
from tests.fakes.github.hooks import WebhookSender
from tests.fakes.github.shapes import Shapes, error_body
from tests.fakes.github.state import (
    App,
    FakeEnvironment,
    FakeError,
    FakeGitHubState,
    FakeJob,
    Fault,
    Token,
    User,
    iso,
    now,
)

LEVEL = {"read": 1, "write": 2, "admin": 3}
JWT_MAX_LIFETIME = 600  # GitHub: "no more than 10 minutes into the future"
CLOCK_LEEWAY = 60


class Principal:
    def __init__(
        self, kind: str, *, token: Token | None = None, user: User | None = None, raw: str = ""
    ) -> None:
        self.kind = kind  # "app" | "installation" | "user" | "anonymous"
        self.token = token
        self.user = user
        self.raw = raw


def create_app(state: FakeGitHubState, store: GitStore, root_url: str) -> FastAPI:
    app = FastAPI(title="fake GitHub", docs_url=None, redoc_url=None, openapi_url=None)
    shapes = Shapes(state, root_url)
    gh_app = state.app
    sender = WebhookSender(
        url=gh_app.webhook_url if gh_app else None,
        secret=gh_app.webhook_secret if gh_app else None,
        app_id=gh_app.id if gh_app else 0,
    )
    app.state.fake = state
    app.state.sender = sender
    app.state.store = store
    app.state.shapes = shapes

    # --- auth ----------------------------------------------------------------------------

    def principal(request: Request) -> Principal:
        header = request.headers.get("authorization", "")
        scheme, _, cred = header.partition(" ")
        cred = cred.strip()
        if not cred:
            return Principal("anonymous")
        if scheme.lower() == "basic":
            try:
                _user, _, cred = base64.b64decode(cred).decode().partition(":")
            except (binascii.Error, UnicodeDecodeError) as exc:
                raise FakeError(401, "Bad credentials") from exc
        if cred.count(".") == 2:
            return Principal("app", raw=_verify_jwt(cred))
        tok = state.token(cred)
        if tok:
            return Principal("installation", token=tok, raw=cred)
        user = state.user_by_token(cred)
        if user:
            return Principal("user", user=user, raw=cred)
        raise FakeError(401, "Bad credentials")

    def _verify_jwt(token: str) -> str:
        if not state.app:
            raise FakeError(401, "A JSON web token could not be decoded")
        try:
            claims = jwt.decode(
                token,
                state.app.public_key_pem,
                algorithms=["RS256"],
                options={"require": ["iat", "exp", "iss"], "verify_iat": False},
                leeway=CLOCK_LEEWAY,
            )
        except jwt.ExpiredSignatureError as exc:
            raise FakeError(
                401,
                "'Expiration time' claim ('exp') must be a numeric value representing the "
                "future time at which the assertion expires",
            ) from exc
        except jwt.PyJWTError as exc:
            raise FakeError(401, "A JSON web token could not be decoded") from exc
        if str(claims["iss"]) != str(state.app.id):
            raise FakeError(401, "Integration not found")
        if claims["iat"] > time.time() + CLOCK_LEEWAY:
            raise FakeError(
                401,
                "'Issued at' claim ('iat') must be an Integer representing the time that the "
                "assertion was issued",
            )
        if claims["exp"] - time.time() > JWT_MAX_LIFETIME + CLOCK_LEEWAY:
            raise FakeError(401, "'Expiration time' claim ('exp') is too far in the future")
        return token

    def need_app(p: Principal) -> None:
        if p.kind != "app":
            raise FakeError(401, "A JSON web token could not be decoded")

    def need_installation(p: Principal, org: str, permission: str, level: str) -> Token:
        if p.kind != "installation" or not p.token:
            raise FakeError(
                401 if p.kind == "anonymous" else 403,
                "Requires authentication"
                if p.kind == "anonymous"
                else "Resource not accessible by integration",
            )
        inst = state.installations[p.token.installation_id]
        if inst.account.lower() != org.lower():
            raise FakeError(404, "Not Found")
        have = p.token.permissions.get(permission)
        if not have or LEVEL[have] < LEVEL[level]:
            raise FakeError(403, "Resource not accessible by integration")
        return p.token

    def require_app() -> App:
        if state.app is None:
            raise FakeError(500, "no GitHub App registered in the fake")
        return state.app

    def bot() -> User:
        return state.get_user(f"{require_app().slug}[bot]")

    def paged(request: Request, items: list[Any], default_per_page: int = 30) -> JSONResponse:
        """GitHub-style pagination: page/per_page (max 100) and a Link header (next, last)."""
        try:
            page = max(1, int(request.query_params.get("page", "1")))
            per_page = min(100, max(1, int(request.query_params.get("per_page", default_per_page))))
        except ValueError as exc:
            raise FakeError(
                422, "Validation Failed", [{"code": "invalid", "field": "page"}]
            ) from exc
        last = max(1, -(-len(items) // per_page))
        chunk = items[(page - 1) * per_page : page * per_page]
        links = []
        base = str(request.url.replace(query=None))

        def link(n: int, rel: str) -> str:
            return f'<{base}?per_page={per_page}&page={n}>; rel="{rel}"'

        if page > 1:
            links += [link(page - 1, "prev"), link(1, "first")]
        if page < last:
            links += [link(page + 1, "next"), link(last, "last")]
        headers = {"Link": ", ".join(links)} if links else {}
        return JSONResponse(chunk, headers=headers)

    # --- errors, rate limits, faults -----------------------------------------------------

    @app.exception_handler(FakeError)
    async def _fake_error(_request: Request, exc: FakeError) -> JSONResponse:
        return JSONResponse(
            error_body(exc.status, exc.message, exc.errors),
            status_code=exc.status,
            headers=exc.headers,
        )

    @app.middleware("http")
    async def _api_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if not request.url.path.startswith("/api/v3/"):
            return await call_next(request)
        path = request.url.path[len("/api/v3") :]
        cred = request.headers.get("authorization", "") or (
            request.client.host if request.client else "anon"
        )
        fault = state.take_fault(request.method, path)
        limit, remaining, reset, exceeded = state.count_request(cred)
        rl = {
            "x-ratelimit-limit": str(limit),
            "x-ratelimit-remaining": str(remaining),
            "x-ratelimit-used": str(limit - remaining),
            "x-ratelimit-reset": str(reset),
            "x-ratelimit-resource": "core",
            "x-github-api-version-selected": "2022-11-28",
            "x-github-request-id": secrets.token_hex(8).upper(),
        }
        if exceeded or (fault and fault.kind == "primary"):
            reset_at = int(time.time()) + (fault.retry_after if fault else reset - int(time.time()))
            rl.update(
                {
                    "x-ratelimit-remaining": "0",
                    "x-ratelimit-used": str(limit),
                    "x-ratelimit-reset": str(reset_at),
                }
            )
            return JSONResponse(
                {
                    "message": "API rate limit exceeded for installation.",
                    "documentation_url": "https://docs.github.com/rest/using-the-rest-api/rate-limits-for-the-rest-api",
                    "status": "403",
                },
                status_code=403,
                headers=rl,
            )
        if fault and fault.kind == "secondary":
            rl["retry-after"] = str(fault.retry_after)
            return JSONResponse(
                {
                    "message": "You have exceeded a secondary rate limit. "
                    "Please wait a few minutes before you try again.",
                    "documentation_url": "https://docs.github.com/rest/using-the-rest-api/"
                    "rate-limits-for-the-rest-api#about-secondary-rate-limits",
                    "status": "403",
                },
                status_code=403,
                headers=rl,
            )
        if fault and fault.kind == "server_error":
            return JSONResponse({"message": "Server Error"}, status_code=502, headers=rl)
        if fault and fault.kind == "forbidden":
            return JSONResponse(
                {"message": "Resource not accessible by integration", "status": "403"},
                status_code=403,
                headers=rl,
            )
        if fault and fault.kind == "unprocessable":
            return JSONResponse(
                error_body(422, "Validation Failed", [{"code": "custom", "message": "refused"}]),
                status_code=422,
                headers=rl,
            )
        response = await call_next(request)
        for k, v in rl.items():
            response.headers[k] = v
        return response

    # --- apps ----------------------------------------------------------------------------

    @app.get("/api/v3/orgs/{org}/installation")
    async def get_org_installation(org: str, request: Request) -> Any:
        need_app(principal(request))
        return shapes.installation(state.installation_for_org(org), require_app())

    @app.post("/api/v3/app/installations/{installation_id}/access_tokens", status_code=201)
    async def create_access_token(installation_id: int, request: Request) -> Any:
        need_app(principal(request))
        raw = await request.body()
        body = await request.json() if raw else {}
        tok = state.issue_installation_token(
            installation_id,
            repositories=body.get("repositories"),
            permissions=body.get("permissions"),
        )
        return shapes.installation_token(tok)

    # --- users ---------------------------------------------------------------------------

    @app.get("/api/v3/users/{username}")
    async def get_user(username: str, request: Request) -> Any:
        principal(request)  # any valid credential, or none
        user = state.users.get(username.lower()) or state.orgs.get(username.lower())
        if not user:
            raise FakeError(404, "Not Found")
        return shapes.public_user(user)

    @app.get("/api/v3/user/{account_id:int}")
    async def get_user_by_id(account_id: int, request: Request) -> Any:
        """GET /user/{account_id}: the durable id, which survives a rename."""
        principal(request)
        return shapes.public_user(state.get_account_by_id(account_id))

    @app.get("/avatars/u/{account_id}")
    async def avatar(account_id: int) -> Response:
        """A small picture with the account's first letter (GitHub serves a photo here)."""
        try:
            letter = state.get_account_by_id(account_id).login[:1].upper()
        except FakeError:
            letter = "?"
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">'
            '<rect width="64" height="64" fill="#5b6b7a"/>'
            '<text x="32" y="42" font-size="30" text-anchor="middle" fill="#ffffff" '
            f'font-family="sans-serif">{html.escape(letter)}</text></svg>'
        )
        return Response(svg, media_type="image/svg+xml")

    # --- repositories --------------------------------------------------------------------

    @app.get("/api/v3/repos/{owner}/{repo}")
    async def get_repo(owner: str, repo: str, request: Request) -> Any:
        p = principal(request)
        r = state.get_repo(owner, repo)
        if p.kind == "installation":
            need_installation(p, owner, "metadata", "read")
        elif not (p.user and state.can_access(r, p.user.login, write=False)) and r.private:
            raise FakeError(404, "Not Found")
        return shapes.full_repository(r)

    @app.patch("/api/v3/repos/{owner}/{repo}")
    async def update_repo(owner: str, repo: str, request: Request) -> Any:
        """PATCH /repos/{owner}/{repo}: only ``archived`` matters here (archive or un-archive,
        the close policy). Anything else on an archived repository is refused, as on GitHub."""
        need_installation(principal(request), owner, "administration", "write")
        r = state.get_repo(owner, repo)
        raw = await request.body()
        body = await request.json() if raw else {}
        if r.archived and body.get("archived") is not False:
            raise FakeError(403, "Repository was archived so is read-only.")
        if "archived" in body:
            r.archived = bool(body["archived"])
        return shapes.full_repository(r)

    @app.post("/api/v3/repos/{owner}/{repo}/transfer", status_code=202)
    async def transfer_repo(owner: str, repo: str, request: Request) -> Any:
        """POST /repos/{owner}/{repo}/transfer: 202 with the repository as it was (GitHub: "the
        response will contain the original owner, and the transfer will continue
        asynchronously")."""
        need_installation(principal(request), owner, "administration", "write")
        r = state.get_repo(owner, repo)
        body = await request.json()
        new_owner = str(body.get("new_owner") or "")
        if not new_owner:
            raise FakeError(
                422,
                "Validation Failed",
                [{"resource": "Repository", "code": "missing_field", "field": "new_owner"}],
            )
        before = shapes.minimal_repository(r)
        state.request_transfer(r, new_owner)
        return JSONResponse(before, status_code=202)

    @app.get("/api/v3/repositories/{repo_id:int}")
    async def get_repo_by_id(repo_id: int, request: Request) -> Any:
        """GET /repositories/{id}: follows renames and transfers. An installation sees only its
        org's repositories, so a repository transferred to a person answers 404 to the App."""
        p = principal(request)
        r = state.repo_by_id(repo_id)
        if p.kind == "installation":
            need_installation(p, r.owner, "metadata", "read")
        elif not (p.user and state.can_access(r, p.user.login, write=False)) and r.private:
            raise FakeError(404, "Not Found")
        return shapes.full_repository(r)

    @app.post("/api/v3/repos/{template_owner}/{template_repo}/generate", status_code=201)
    async def generate(template_owner: str, template_repo: str, request: Request) -> Any:
        body = await request.json()
        owner, name = body.get("owner"), body.get("name")
        if not owner or not name:
            raise FakeError(
                422,
                "Validation Failed",
                [{"resource": "Repository", "code": "missing_field", "field": "name"}],
            )
        p = principal(request)
        need_installation(p, template_owner, "contents", "read")
        need_installation(p, owner, "administration", "write")
        template = state.get_repo(template_owner, template_repo)
        if not template.is_template:
            raise FakeError(
                422,
                "Validation Failed",
                [
                    {
                        "resource": "Repository",
                        "code": "custom",
                        "field": "template",
                        "message": f"{template.full_name} is not a template repository",
                    }
                ],
            )
        new = state.add_repo(
            owner,
            name,
            private=bool(body.get("private", False)),
            description=body.get("description"),
        )
        new.template_full_name = template.full_name
        store.init_bare(new.owner, new.name, template.default_branch)
        delay = state.limits.template_copy_delay
        new.ready_at = time.time() + delay

        def populate() -> None:
            store.generate_from_template(
                (template.owner, template.name), (new.owner, new.name), template.default_branch
            )
            new.pushed_at = now()

        if delay > 0:
            threading.Timer(delay, populate).start()
        else:
            populate()
        return shapes.full_repository(new)

    @app.get("/api/v3/repos/{owner}/{repo}/commits")
    async def list_commits(owner: str, repo: str, request: Request) -> Any:
        need_installation(principal(request), owner, "contents", "read")
        r = state.get_repo(owner, repo)
        commits = store.log(r.owner, r.name, 1000)
        if not commits:
            raise FakeError(409, "Git Repository is empty.")
        return paged(
            request,
            [
                shapes.commit(r, c.sha, c.message, c.author, c.email, c.date, c.parents)
                for c in commits
            ],
        )

    # --- collaborators and invitations ---------------------------------------------------

    @app.get("/api/v3/repos/{owner}/{repo}/collaborators")
    async def list_collaborators(
        owner: str, repo: str, request: Request, affiliation: str = "all"
    ) -> Any:
        need_installation(principal(request), owner, "metadata", "read")
        r = state.get_repo(owner, repo)
        members = state.org_members.get(r.owner.lower(), set()) | state.org_owners.get(
            r.owner.lower(), set()
        )
        out = []
        for login, perm in r.collaborators.items():
            if affiliation == "outside" and login in members:
                continue
            if affiliation == "direct" or affiliation in ("all", "outside"):
                out.append(shapes.collaborator(state.get_user(login), perm))
        return paged(request, out)

    @app.get("/api/v3/repos/{owner}/{repo}/collaborators/{username}")
    async def check_collaborator(
        owner: str, repo: str, username: str, request: Request
    ) -> Response:
        need_installation(principal(request), owner, "metadata", "read")
        r = state.get_repo(owner, repo)
        return Response(status_code=204 if username.lower() in r.collaborators else 404)

    @app.put("/api/v3/repos/{owner}/{repo}/collaborators/{username}")
    async def add_collaborator(owner: str, repo: str, username: str, request: Request) -> Any:
        need_installation(principal(request), owner, "administration", "write")
        raw = await request.body()
        body = await request.json() if raw else {}
        permission = body.get("permission", "push")
        if permission not in ("pull", "triage", "push", "maintain", "admin"):
            raise FakeError(
                422,
                "Validation Failed",
                [{"resource": "Repository", "code": "invalid", "field": "permission"}],
            )
        r = state.get_repo(owner, repo)
        inv = state.add_collaborator(r, username, permission, bot().login)
        if inv is None:
            return Response(status_code=204)
        return JSONResponse(shapes.invitation(inv), status_code=201)

    @app.delete("/api/v3/repos/{owner}/{repo}/collaborators/{username}", status_code=204)
    async def remove_collaborator(
        owner: str, repo: str, username: str, request: Request, background: BackgroundTasks
    ) -> Response:
        p = principal(request)
        tok = need_installation(p, owner, "administration", "write")
        r = state.get_repo(owner, repo)
        if state.remove_collaborator(r, username):
            member = state.get_user(username)
            background.add_task(
                sender.send,
                "member",
                shapes.member_event(
                    "removed", r, member, bot(), state.installations[tok.installation_id], None
                ),
            )
        return Response(status_code=204, background=background)

    @app.get("/api/v3/repos/{owner}/{repo}/invitations")
    async def list_invitations(owner: str, repo: str, request: Request) -> Any:
        need_installation(principal(request), owner, "administration", "read")
        r = state.get_repo(owner, repo)
        return paged(
            request,
            [shapes.invitation(i) for i in state.invitations.values() if i.repo == r.full_name],
        )

    @app.delete("/api/v3/repos/{owner}/{repo}/invitations/{invitation_id}", status_code=204)
    async def delete_invitation(
        owner: str, repo: str, invitation_id: int, request: Request
    ) -> Response:
        need_installation(principal(request), owner, "administration", "write")
        r = state.get_repo(owner, repo)
        inv = state.invitations.get(invitation_id)
        if inv and inv.repo == r.full_name:
            del state.invitations[invitation_id]
        return Response(status_code=204)

    @app.get("/api/v3/user/repository_invitations")
    async def list_my_invitations(request: Request) -> Any:
        """GET /user/repository_invitations: the open invitations of the signed-in person."""
        p = principal(request)
        if p.kind != "user" or not p.user:
            raise FakeError(401, "Requires authentication")
        login = p.user.login.lower()
        return paged(
            request,
            [
                shapes.invitation(i)
                for i in state.invitations.values()
                if i.invitee.lower() == login and not i.expired
            ],
        )

    @app.patch("/api/v3/user/repository_invitations/{invitation_id}", status_code=204)
    async def accept_invitation(
        invitation_id: int, request: Request, background: BackgroundTasks
    ) -> Response:
        p = principal(request)
        if p.kind != "user" or not p.user:
            raise FakeError(
                401 if p.kind == "anonymous" else 403,
                "Requires authentication"
                if p.kind == "anonymous"
                else "Resource not accessible by integration",
            )
        repo, inv = state.accept_invitation(invitation_id, p.user)
        inst = state.installation_for_org(repo.owner)
        # member.added: "A GitHub user accepted an invitation to a repository."
        background.add_task(
            sender.send,
            "member",
            shapes.member_event("added", repo, p.user, p.user, inst, inv.permission),
        )
        return Response(status_code=204, background=background)

    # --- Actions secrets (wiring the deploy workflow to the team namespace, GIT-03) -------

    @app.get("/api/v3/repos/{owner}/{repo}/actions/secrets/public-key")
    async def actions_public_key(owner: str, repo: str, request: Request) -> Any:
        need_installation(principal(request), owner, "secrets", "read")
        return shapes.actions_public_key(state.get_repo(owner, repo))

    @app.put("/api/v3/repos/{owner}/{repo}/actions/secrets/{name}")
    async def put_actions_secret(owner: str, repo: str, name: str, request: Request) -> Response:
        need_installation(principal(request), owner, "secrets", "write")
        r = state.get_repo(owner, repo)
        body = await request.json()
        if body.get("key_id") != r.actions_key_id:
            raise FakeError(
                422,
                "Validation Failed",
                [{"resource": "Secret", "code": "invalid", "field": "key_id"}],
            )
        try:
            SealedBox(r.actions_key).decrypt(base64.b64decode(body["encrypted_value"]))
        except Exception as exc:
            raise FakeError(
                422,
                "Validation Failed",
                [{"resource": "Secret", "code": "invalid", "field": "encrypted_value"}],
            ) from exc
        existed = name.upper() in r.actions_secrets
        r.actions_secrets[name.upper()] = (body["encrypted_value"], now())
        return Response(status_code=204 if existed else 201)

    @app.delete("/api/v3/repos/{owner}/{repo}/actions/secrets/{name}", status_code=204)
    async def delete_actions_secret(owner: str, repo: str, name: str, request: Request) -> Response:
        need_installation(principal(request), owner, "secrets", "write")
        r = state.get_repo(owner, repo)
        if r.actions_secrets.pop(name.upper(), None) is None:
            raise FakeError(404, "Not Found")
        return Response(status_code=204)

    # --- deployment environments (F-03: PC_KUBECONFIG only for runs on main) ---------------

    def _plan_allows_environments(r: Any) -> None:
        if r.private and not state.limits.environments_on_private_repos:
            raise FakeError(
                403, "Upgrade to GitHub Pro or make this repository public to enable this feature."
            )

    def _environment(r: Any, name: str) -> FakeEnvironment:
        _plan_allows_environments(r)
        env: FakeEnvironment | None = r.environments.get(name.lower())
        if env is None:
            raise FakeError(404, "Not Found")
        return env

    def _environment_shape(r: Any, env: FakeEnvironment) -> dict[str, Any]:
        policy = (
            {
                "protected_branches": env.protected_branches,
                "custom_branch_policies": env.custom_branch_policies,
            }
            if env.protected_branches or env.custom_branch_policies
            else None
        )
        return {
            "id": env.id,
            "node_id": f"EN_{env.id}",
            "name": env.name,
            "url": f"{root_url}/api/v3/repos/{r.full_name}/environments/{env.name}",
            "html_url": f"{root_url}/{r.full_name}/deployments/activity_log?environments_filter="
            f"{env.name}",
            "created_at": iso(env.created_at),
            "updated_at": iso(env.created_at),
            "protection_rules": [],
            "deployment_branch_policy": policy,
        }

    def _policy_shape(policy_id: int, pattern: str, kind: str) -> dict[str, Any]:
        return {"id": policy_id, "node_id": f"DBP_{policy_id}", "name": pattern, "type": kind}

    @app.put("/api/v3/repos/{owner}/{repo}/environments/{name}")
    async def put_environment(owner: str, repo: str, name: str, request: Request) -> Any:
        need_installation(principal(request), owner, "administration", "write")
        r = state.get_repo(owner, repo)
        _plan_allows_environments(r)
        raw = await request.body()
        body = await request.json() if raw else {}
        env = r.environments.get(name.lower())
        if env is None:
            env = r.environments[name.lower()] = FakeEnvironment(state.next_id(), name)
        if "deployment_branch_policy" in body:
            policy = body["deployment_branch_policy"] or {}
            protected = bool(policy.get("protected_branches"))
            custom = bool(policy.get("custom_branch_policies"))
            if policy and protected == custom:
                raise FakeError(
                    422,
                    "Validation Failed",
                    [
                        {
                            "resource": "Environment",
                            "code": "invalid",
                            "field": "deployment_branch_policy",
                        }
                    ],
                )
            env.protected_branches, env.custom_branch_policies = protected, custom
            if not custom:
                env.branch_policies.clear()
        return _environment_shape(r, env)

    @app.get("/api/v3/repos/{owner}/{repo}/environments/{name}")
    async def get_environment(owner: str, repo: str, name: str, request: Request) -> Any:
        need_installation(principal(request), owner, "metadata", "read")
        r = state.get_repo(owner, repo)
        return _environment_shape(r, _environment(r, name))

    @app.get("/api/v3/repos/{owner}/{repo}/environments/{name}/deployment-branch-policies")
    async def list_branch_policies(owner: str, repo: str, name: str, request: Request) -> Any:
        need_installation(principal(request), owner, "metadata", "read")
        env = _environment(state.get_repo(owner, repo), name)
        items = [_policy_shape(i, n, k) for i, (n, k) in env.branch_policies.items()]
        return {"total_count": len(items), "branch_policies": items}

    @app.post("/api/v3/repos/{owner}/{repo}/environments/{name}/deployment-branch-policies")
    async def create_branch_policy(owner: str, repo: str, name: str, request: Request) -> Any:
        need_installation(principal(request), owner, "administration", "write")
        env = _environment(state.get_repo(owner, repo), name)
        if not env.custom_branch_policies:
            raise FakeError(404, "Not Found")
        body = await request.json()
        pattern, kind = str(body.get("name", "")), str(body.get("type") or "branch")
        if not pattern or kind not in ("branch", "tag"):
            raise FakeError(422, "Validation Failed")
        policy_id = state.next_id()
        env.branch_policies[policy_id] = (pattern, kind)
        return _policy_shape(policy_id, pattern, kind)

    @app.delete(
        "/api/v3/repos/{owner}/{repo}/environments/{name}/deployment-branch-policies/{policy_id}",
        status_code=204,
    )
    async def delete_branch_policy(
        owner: str, repo: str, name: str, policy_id: int, request: Request
    ) -> Response:
        need_installation(principal(request), owner, "administration", "write")
        env = _environment(state.get_repo(owner, repo), name)
        if env.branch_policies.pop(policy_id, None) is None:
            raise FakeError(404, "Not Found")
        return Response(status_code=204)

    @app.get("/api/v3/repos/{owner}/{repo}/environments/{name}/secrets/public-key")
    async def environment_public_key(owner: str, repo: str, name: str, request: Request) -> Any:
        need_installation(principal(request), owner, "environments", "read")
        env = _environment(state.get_repo(owner, repo), name)
        return {"key_id": env.key_id, "key": base64.b64encode(bytes(env.key.public_key)).decode()}

    @app.put("/api/v3/repos/{owner}/{repo}/environments/{name}/secrets/{secret}")
    async def put_environment_secret(
        owner: str, repo: str, name: str, secret: str, request: Request
    ) -> Response:
        need_installation(principal(request), owner, "environments", "write")
        env = _environment(state.get_repo(owner, repo), name)
        body = await request.json()
        if body.get("key_id") != env.key_id:
            raise FakeError(
                422,
                "Validation Failed",
                [{"resource": "Secret", "code": "invalid", "field": "key_id"}],
            )
        try:
            SealedBox(env.key).decrypt(base64.b64decode(body["encrypted_value"]))
        except Exception as exc:
            raise FakeError(
                422,
                "Validation Failed",
                [{"resource": "Secret", "code": "invalid", "field": "encrypted_value"}],
            ) from exc
        existed = secret.upper() in env.secrets
        env.secrets[secret.upper()] = (body["encrypted_value"], now())
        return Response(status_code=204 if existed else 201)

    # --- Actions runs: a deploy's jobs and logs (why it failed, E10.S2, GIT-09) ---------------

    log_links: dict[str, tuple[str, float]] = {}  # download token -> (log, expires)
    # GitHub's download links are on another host (a blob store): here "localhost" instead of
    # "127.0.0.1", another origin, so a client must not carry the App's token there.
    log_origin = root_url.replace("127.0.0.1", "localhost")
    app.state.log_download_headers = []

    def _job_shape(r: Any, job: FakeJob) -> dict[str, Any]:
        base = f"{root_url}/api/v3/repos/{r.full_name}/actions"
        stamp = iso(now())
        return {
            "id": job.id,
            "run_id": job.run_id,
            "run_attempt": job.attempt,
            "run_url": f"{base}/runs/{job.run_id}",
            "node_id": f"J_{job.id}",
            "head_sha": job.head_sha,
            "url": f"{base}/jobs/{job.id}",
            "html_url": f"{root_url}/{r.full_name}/actions/runs/{job.run_id}/job/{job.id}",
            "status": job.status,
            "conclusion": job.conclusion,
            "created_at": stamp,
            "started_at": stamp,
            "completed_at": stamp if job.status == "completed" else None,
            "name": job.name,
            "steps": [
                {
                    "name": name,
                    "status": "completed",
                    "conclusion": conclusion,
                    "number": i,
                    "started_at": stamp,
                    "completed_at": stamp,
                }
                for i, (name, conclusion) in enumerate(job.steps, start=1)
            ],
            "check_run_url": f"{root_url}/api/v3/repos/{r.full_name}/check-runs/{job.id}",
            "labels": ["ubuntu-latest"],
            "runner_id": 1,
            "runner_name": "GitHub Actions 1",
            "runner_group_id": 1,
            "runner_group_name": "GitHub Actions",
            "workflow_name": "deploy",
            "head_branch": "main",
        }

    @app.get("/api/v3/repos/{owner}/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs")
    async def list_run_jobs(
        owner: str, repo: str, run_id: int, attempt: int, request: Request
    ) -> Any:
        need_installation(principal(request), owner, "actions", "read")
        r = state.get_repo(owner, repo)
        jobs = r.runs.get((run_id, attempt))
        if jobs is None:
            raise FakeError(404, "Not Found")
        return {"total_count": len(jobs), "jobs": [_job_shape(r, j) for j in jobs]}

    @app.get("/api/v3/repos/{owner}/{repo}/actions/jobs/{job_id}/logs")
    async def job_logs(owner: str, repo: str, job_id: int, request: Request) -> Response:
        need_installation(principal(request), owner, "actions", "read")
        r = state.get_repo(owner, repo)
        job = next((j for jobs in r.runs.values() for j in jobs if j.id == job_id), None)
        if job is None:
            raise FakeError(404, "Not Found")
        # GitHub: a redirect to a download link that works for one minute, without auth.
        link = secrets.token_urlsafe(16)
        log_links[link] = (job.log, time.time() + 60)
        return Response(
            status_code=302, headers={"Location": f"{log_origin}/_fake/job-logs/{link}"}
        )

    @app.get("/_fake/job-logs/{link}")
    async def job_log_download(link: str, request: Request) -> Response:
        app.state.log_download_headers.append(dict(request.headers))
        found = log_links.get(link)
        if found is None or found[1] < time.time():
            return Response("expired", status_code=404, media_type="text/plain")
        return Response(found[0].encode(), media_type="text/plain; charset=utf-8")

    @app.post("/_fake/repos/{owner}/{repo}/actions/runs", status_code=201)
    async def fake_add_run(owner: str, repo: str, request: Request) -> Any:
        """Record an Actions run: ``{"run_id", "attempt", "head_sha", "jobs": [{"name",
        "conclusion", "steps": [{"name", "conclusion"}], "log"}]}``. Answers the job ids."""
        r = state.get_repo(owner, repo)
        body = await request.json()
        run_id, attempt = int(body["run_id"]), int(body.get("attempt", 1))
        jobs = [
            FakeJob(
                id=state.next_id(),
                run_id=run_id,
                attempt=attempt,
                name=str(j.get("name", "deploy")),
                conclusion=j.get("conclusion"),
                steps=[(str(s["name"]), s.get("conclusion")) for s in j.get("steps", [])],
                log=str(j.get("log", "")),
                head_sha=str(body.get("head_sha", "0" * 40)),
            )
            for j in body.get("jobs", [])
        ]
        r.runs[(run_id, attempt)] = jobs
        return {"job_ids": [j.id for j in jobs]}

    # --- Actions variables (non-secret deploy settings: image, app host, GIT-03) -----------

    def _variable_name(raw: str) -> str:
        name = raw.upper()
        if not name or not all(c.isalnum() or c == "_" for c in name) or name[0].isdigit():
            raise FakeError(
                422,
                "Validation Failed",
                [{"resource": "Variable", "code": "invalid", "field": "name"}],
            )
        return name

    @app.post("/api/v3/repos/{owner}/{repo}/actions/variables", status_code=201)
    async def create_actions_variable(owner: str, repo: str, request: Request) -> Any:
        need_installation(principal(request), owner, "actions_variables", "write")
        r = state.get_repo(owner, repo)
        body = await request.json()
        name = _variable_name(str(body.get("name", "")))
        if name in r.actions_variables:
            raise FakeError(409, "Already exists - Variable already exists")
        stamp = now()
        r.actions_variables[name] = (str(body.get("value", "")), stamp, stamp)
        return JSONResponse({}, status_code=201)

    @app.patch("/api/v3/repos/{owner}/{repo}/actions/variables/{name}", status_code=204)
    async def update_actions_variable(
        owner: str, repo: str, name: str, request: Request
    ) -> Response:
        need_installation(principal(request), owner, "actions_variables", "write")
        r = state.get_repo(owner, repo)
        key = _variable_name(name)
        if key not in r.actions_variables:
            raise FakeError(404, "Not Found")
        body = await request.json()
        _, created, _ = r.actions_variables[key]
        r.actions_variables[key] = (str(body.get("value", "")), created, now())
        return Response(status_code=204)

    @app.delete("/api/v3/repos/{owner}/{repo}/actions/variables/{name}", status_code=204)
    async def delete_actions_variable(
        owner: str, repo: str, name: str, request: Request
    ) -> Response:
        need_installation(principal(request), owner, "actions_variables", "write")
        r = state.get_repo(owner, repo)
        key = _variable_name(name)
        if r.actions_variables.pop(key, None) is None:
            raise FakeError(404, "Not Found")
        return Response(status_code=204)

    @app.get("/api/v3/repos/{owner}/{repo}/actions/variables/{name}")
    async def get_actions_variable(owner: str, repo: str, name: str, request: Request) -> Any:
        need_installation(principal(request), owner, "actions_variables", "read")
        r = state.get_repo(owner, repo)
        key = _variable_name(name)
        if key not in r.actions_variables:
            raise FakeError(404, "Not Found")
        return shapes.actions_variable(r, key)

    # --- git over smart HTTP ---------------------------------------------------------------

    @app.api_route("/{owner}/{repo}.git/{rest:path}", methods=["GET", "POST"])
    async def git_http(owner: str, repo: str, rest: str, request: Request) -> Response:
        r = state.get_repo(owner, repo)
        service = request.query_params.get("service", "") or rest.rsplit("/", 1)[-1]
        write = "receive-pack" in service
        try:
            p = principal(request)
        except FakeError:
            p = Principal("anonymous")
        allowed = False
        who = "anonymous"
        if (
            p.kind == "installation"
            and p.token
            and state.installations[p.token.installation_id].account.lower() == r.owner.lower()
        ):
            have = p.token.permissions.get("contents", "")
            allowed = bool(have) and (LEVEL[have] >= LEVEL["write"] if write else True)
            who = "x-access-token"
        elif p.kind == "user" and p.user:
            allowed = state.can_access(r, p.user.login, write=write)
            who = p.user.login
        elif not r.private and not write:
            allowed = True
        if allowed and write and r.archived:
            return Response(
                f"remote: This repository was archived so it is read-only.\n"
                f"fatal: unable to access '{r.full_name}.git': The requested URL returned "
                "error: 403\n",
                status_code=403,
            )
        if not allowed:
            if p.kind == "anonymous":
                return Response(
                    "Authentication required\n",
                    status_code=401,
                    headers={"WWW-Authenticate": 'Basic realm="GitHub"'},
                )
            return Response(
                f"remote: Permission to {r.full_name}.git denied to {who}.\n", status_code=403
            )
        status, headers, payload = store.http_backend(
            method=request.method,
            path_info=f"/{r.owner.lower()}/{r.name.lower()}.git/{rest}",
            query=request.url.query,
            content_type=request.headers.get("content-type"),
            content_encoding=request.headers.get("content-encoding"),
            body=await request.body(),
            remote_user=who,
        )
        if write and status == 200 and request.method == "POST":
            r.pushed_at = now()
        return Response(payload, status_code=status, headers=dict(headers))

    # --- test controls (not GitHub) ------------------------------------------------------

    @app.post("/_fake/users")
    async def fake_add_user(request: Request) -> Any:
        body = await request.json()
        user = state.users.get(body["login"].lower()) or state.add_user(
            body["login"], name=body.get("name")
        )
        return {"login": user.login, "id": user.id, "token": user.token}

    @app.post("/_fake/users/{login}/rename")
    async def fake_rename_user(login: str, request: Request) -> Any:
        """Someone renames their account on GitHub: new login, same id."""
        body = await request.json()
        user = state.rename_user(login, body["new_login"])
        return {"login": user.login, "id": user.id}

    @app.delete("/_fake/users/{login}", status_code=204)
    async def fake_delete_user(login: str) -> Response:
        """Someone deletes their account: their login and id both stop resolving."""
        state.delete_user(login)
        return Response(status_code=204)

    @app.post("/_fake/orgs/{org}/members")
    async def fake_org_member(org: str, request: Request, background: BackgroundTasks) -> Response:
        """An org owner adds/removes a member in the UI: emits the ``organization`` webhook."""
        body = await request.json()
        o = state.get_org(org)
        user = state.get_user(body["login"])
        action = body.get("action", "member_added")
        members = state.org_members[o.login.lower()]
        (members.add if action == "member_added" else members.discard)(user.login.lower())
        inst = state.installation_for_org(o.login)
        background.add_task(
            sender.send, "organization", shapes.organization_event(action, o, user, bot(), inst)
        )
        return Response(status_code=204, background=background)

    @app.get("/_fake/deliveries")
    async def fake_deliveries() -> Any:
        return [d.summary() for d in sender.deliveries]

    @app.post("/_fake/deliveries/{guid}/redeliver")
    async def fake_redeliver(guid: str) -> Any:
        return (await sender.redeliver(guid)).summary()

    @app.post("/_fake/faults", status_code=204)
    async def fake_fault(request: Request) -> Response:
        body = await request.json()
        state.faults.append(
            Fault(
                body["kind"],
                body.get("path_prefix", ""),
                body.get("method"),
                int(body.get("count", 1)),
                int(body.get("retry_after", 1)),
            )
        )
        return Response(status_code=204)

    @app.post("/_fake/limits", status_code=204)
    async def fake_limits(request: Request) -> Response:
        for key, value in (await request.json()).items():
            setattr(state.limits, key, value)
        return Response(status_code=204)

    @app.post("/_fake/invitations/{invitation_id}/expire", status_code=204)
    async def fake_expire(invitation_id: int) -> Response:
        from datetime import timedelta

        state.invitations[invitation_id].created_at = now() - timedelta(days=8)
        return Response(status_code=204)

    @app.post("/_fake/transfers/{repo_id}/accept", status_code=204)
    async def fake_accept_transfer(repo_id: int) -> Response:
        """The new owner accepts a transfer that waits for them (``transfer_needs_acceptance``)."""
        if repo_id not in state.pending_transfers:
            raise FakeError(404, "Not Found")
        state.accept_transfer(repo_id)
        return Response(status_code=204)

    @app.get("/_fake/repos/{owner}/{repo}/actions")
    async def fake_actions_env(
        owner: str, repo: str, environment: str | None = None, ref: str = "refs/heads/main"
    ) -> Any:
        """What a workflow run in this repo receives: the decrypted Actions secrets, and the
        variables. A job that names an ``environment`` also gets that environment's secrets,
        if the run's ``ref`` may deploy to it; otherwise GitHub fails the job (409 here)."""
        r = state.get_repo(owner, repo)
        box = SealedBox(r.actions_key)
        found = {
            k: box.decrypt(base64.b64decode(v)).decode() for k, (v, _) in r.actions_secrets.items()
        }
        updated = {k: iso(t) for k, (_, t) in r.actions_secrets.items()}
        if environment is not None:
            env = r.environments.get(environment.lower())
            if env is not None and not env.allows(ref):
                return JSONResponse(
                    {
                        "message": f"{ref} is not allowed to deploy to {environment} due to "
                        "environment protection rules."
                    },
                    status_code=409,
                )
            if env is not None:
                env_box = SealedBox(env.key)
                for k, (v, t) in env.secrets.items():
                    found[k] = env_box.decrypt(base64.b64decode(v)).decode()
                    updated[k] = iso(t)
        return {
            "secrets": found,
            "updated": updated,
            "variables": {k: v for k, (v, _, _) in r.actions_variables.items()},
        }

    @app.get("/_fake/health")
    async def fake_health() -> Any:
        return {"ok": True, "root": root_url, "git_root": str(Path(store.root))}

    return app
