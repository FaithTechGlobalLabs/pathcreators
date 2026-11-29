"""REST and webhook JSON in GitHub's documented shapes, built from the fake's state.

Field lists follow the REST description (api.github.com, 2022-11-28) as encoded in the
githubkit models; tests/test_fake_conformance.py checks every shape against those models
and rejects keys they don't know. URLs follow the GitHub Enterprise Server layout
(API under ``/api/v3``, git and web pages at the root), which is what githubkit and git
expect from a self-hosted GitHub.
"""

from __future__ import annotations

import base64
import hashlib
from typing import Any

from tests.fakes.github.state import (
    LEGACY_PERMISSION,
    App,
    FakeGitHubState,
    Installation,
    Invitation,
    Repo,
    Token,
    User,
    iso,
)


def node_id(kind: str, ident: int) -> str:
    return base64.b64encode(f"0{len(kind)}:{kind}{ident}".encode()).decode().rstrip("=")


class Shapes:
    def __init__(self, state: FakeGitHubState, root_url: str) -> None:
        self.state = state
        self.root = root_url.rstrip("/")
        self.api = f"{self.root}/api/v3"

    # --- users ---------------------------------------------------------------------------

    def simple_user(self, user: User) -> dict[str, Any]:
        api_user = f"{self.api}/users/{user.login}"
        return {
            "login": user.login,
            "id": user.id,
            "node_id": node_id("Organization" if user.type == "Organization" else "User", user.id),
            "avatar_url": f"{self.root}/avatars/u/{user.id}?v=4",
            "gravatar_id": "",
            "url": api_user,
            "html_url": f"{self.root}/{user.login}",
            "followers_url": f"{api_user}/followers",
            "following_url": f"{api_user}/following{{/other_user}}",
            "gists_url": f"{api_user}/gists{{/gist_id}}",
            "starred_url": f"{api_user}/starred{{/owner}}{{/repo}}",
            "subscriptions_url": f"{api_user}/subscriptions",
            "organizations_url": f"{api_user}/orgs",
            "repos_url": f"{api_user}/repos",
            "events_url": f"{api_user}/events{{/privacy}}",
            "received_events_url": f"{api_user}/received_events",
            "type": user.type,
            "user_view_type": "public",
            "site_admin": False,
        }

    def public_user(self, user: User) -> dict[str, Any]:
        """GET /users/{username} (public-user)."""
        return {
            **self.simple_user(user),
            "name": user.name,
            "company": None,
            "blog": "",
            "location": None,
            "email": None,
            "hireable": None,
            "bio": None,
            "twitter_username": None,
            "public_repos": 0,
            "public_gists": 0,
            "followers": 0,
            "following": 0,
            "created_at": iso(user.created_at),
            "updated_at": iso(user.created_at),
        }

    def collaborator(self, user: User, permission: str) -> dict[str, Any]:
        perms = {"pull": True, "triage": False, "push": False, "maintain": False, "admin": False}
        order = ["pull", "triage", "push", "maintain", "admin"]
        for p in order[: order.index(permission) + 1]:
            perms[p] = True
        return {
            **self.simple_user(user),
            "permissions": perms,
            "role_name": LEGACY_PERMISSION[permission],
        }

    # --- apps ----------------------------------------------------------------------------

    def installation(self, inst: Installation, app: App) -> dict[str, Any]:
        org = self.state.get_org(inst.account)
        return {
            "id": inst.id,
            "account": self.simple_user(org),
            "repository_selection": "all",
            "access_tokens_url": f"{self.api}/app/installations/{inst.id}/access_tokens",
            "repositories_url": f"{self.api}/installation/repositories",
            "html_url": f"{self.root}/organizations/{org.login}/settings/installations/{inst.id}",
            "app_id": app.id,
            "client_id": f"Iv1.{hashlib.sha256(str(app.id).encode()).hexdigest()[:16]}",
            "target_id": org.id,
            "target_type": "Organization",
            "permissions": dict(inst.permissions),
            "events": list(inst.events),
            "created_at": iso(inst.created_at),
            "updated_at": iso(inst.created_at),
            "single_file_name": None,
            "has_multiple_single_files": False,
            "single_file_paths": [],
            "app_slug": app.slug,
            "suspended_by": None,
            "suspended_at": None,
            "contact_email": None,
        }

    def installation_token(self, tok: Token) -> dict[str, Any]:
        return {
            "token": tok.value,
            "expires_at": iso(tok.expires_at),
            "permissions": dict(tok.permissions),
            "repository_selection": "all" if tok.repositories is None else "selected",
        }

    # --- repositories --------------------------------------------------------------------

    def _repo_urls(self, repo: Repo) -> dict[str, Any]:
        a = f"{self.api}/repos/{repo.full_name}"
        return {
            "html_url": f"{self.root}/{repo.full_name}",
            "url": a,
            "archive_url": f"{a}/{{archive_format}}{{/ref}}",
            "assignees_url": f"{a}/assignees{{/user}}",
            "blobs_url": f"{a}/git/blobs{{/sha}}",
            "branches_url": f"{a}/branches{{/branch}}",
            "collaborators_url": f"{a}/collaborators{{/collaborator}}",
            "comments_url": f"{a}/comments{{/number}}",
            "commits_url": f"{a}/commits{{/sha}}",
            "compare_url": f"{a}/compare/{{base}}...{{head}}",
            "contents_url": f"{a}/contents/{{+path}}",
            "contributors_url": f"{a}/contributors",
            "deployments_url": f"{a}/deployments",
            "downloads_url": f"{a}/downloads",
            "events_url": f"{a}/events",
            "forks_url": f"{a}/forks",
            "git_commits_url": f"{a}/git/commits{{/sha}}",
            "git_refs_url": f"{a}/git/refs{{/sha}}",
            "git_tags_url": f"{a}/git/tags{{/sha}}",
            "git_url": f"git://{self.root.split('://', 1)[1]}/{repo.full_name}.git",
            "issue_comment_url": f"{a}/issues/comments{{/number}}",
            "issue_events_url": f"{a}/issues/events{{/number}}",
            "issues_url": f"{a}/issues{{/number}}",
            "keys_url": f"{a}/keys{{/key_id}}",
            "labels_url": f"{a}/labels{{/name}}",
            "languages_url": f"{a}/languages",
            "merges_url": f"{a}/merges",
            "milestones_url": f"{a}/milestones{{/number}}",
            "notifications_url": f"{a}/notifications{{?since,all,participating}}",
            "pulls_url": f"{a}/pulls{{/number}}",
            "releases_url": f"{a}/releases{{/id}}",
            "ssh_url": f"git@{self.root.split('://', 1)[1].split(':')[0]}:{repo.full_name}.git",
            "stargazers_url": f"{a}/stargazers",
            "statuses_url": f"{a}/statuses/{{sha}}",
            "subscribers_url": f"{a}/subscribers",
            "subscription_url": f"{a}/subscription",
            "tags_url": f"{a}/tags",
            "teams_url": f"{a}/teams",
            "trees_url": f"{a}/git/trees{{/sha}}",
            "clone_url": f"{self.root}/{repo.full_name}.git",
            "mirror_url": None,
            "hooks_url": f"{a}/hooks",
            "svn_url": f"{self.root}/{repo.full_name}",
        }

    def _repo_common(self, repo: Repo) -> dict[str, Any]:
        owner = self.state.get_account(repo.owner)
        return {
            "id": repo.id,
            "node_id": node_id("Repository", repo.id),
            "name": repo.name,
            "full_name": repo.full_name,
            "owner": self.simple_user(owner),
            "private": repo.private,
            "description": repo.description,
            "fork": False,
            **self._repo_urls(repo),
            "homepage": None,
            "language": None,
            "forks_count": 0,
            "stargazers_count": 0,
            "watchers_count": 0,
            "size": 0,
            "default_branch": repo.default_branch,
            "open_issues_count": 0,
            "is_template": repo.is_template,
            "topics": [],
            "has_issues": True,
            "has_projects": True,
            "has_wiki": not repo.private,
            "has_pages": False,
            "has_downloads": True,
            "has_discussions": False,
            "archived": repo.archived,
            "disabled": False,
            "visibility": "private" if repo.private else "public",
            "pushed_at": iso(repo.pushed_at),
            "created_at": iso(repo.created_at),
            "updated_at": iso(repo.created_at),
            "allow_forking": False,
            "web_commit_signoff_required": False,
            "license": None,
            "forks": 0,
            "open_issues": 0,
            "watchers": 0,
        }

    def full_repository(
        self, repo: Repo, *, permissions: dict[str, bool] | None = None
    ) -> dict[str, Any]:
        """GET /repos/{owner}/{repo} and POST .../generate (full-repository)."""
        out = {
            **self._repo_common(repo),
            "permissions": permissions
            or {"admin": True, "maintain": True, "push": True, "triage": True, "pull": True},
            "allow_rebase_merge": True,
            "allow_squash_merge": True,
            "allow_auto_merge": False,
            "delete_branch_on_merge": False,
            "allow_merge_commit": True,
            "allow_update_branch": False,
            "use_squash_pr_title_as_default": False,
            "squash_merge_commit_title": "COMMIT_OR_PR_TITLE",
            "squash_merge_commit_message": "COMMIT_MESSAGES",
            "merge_commit_title": "MERGE_MESSAGE",
            "merge_commit_message": "PR_TITLE",
            "subscribers_count": 0,
            "network_count": 0,
            "temp_clone_token": "",
            "custom_properties": {},
        }
        org = self.state.orgs.get(repo.owner.lower())
        if org is not None:
            out["organization"] = self.simple_user(org)
        if repo.template_full_name:
            t_owner, t_name = repo.template_full_name.split("/", 1)
            out["template_repository"] = self._repo_common(self.state.get_repo(t_owner, t_name))
        return out

    def minimal_repository(self, repo: Repo) -> dict[str, Any]:
        return self._repo_common(repo)

    def repository_webhooks(self, repo: Repo) -> dict[str, Any]:
        """The ``repository`` object inside webhook payloads."""
        return self._repo_common(repo)

    def invitation(self, inv: Invitation) -> dict[str, Any]:
        owner, name = inv.repo.split("/", 1)
        repo = self.state.get_repo(owner, name)
        return {
            "id": inv.id,
            "node_id": node_id("RepositoryInvitation", inv.id),
            "repository": self.minimal_repository(repo),
            "invitee": self.simple_user(self.state.get_user(inv.invitee)),
            "inviter": self.simple_user(self.state.get_user(inv.inviter)),
            "permissions": LEGACY_PERMISSION[inv.permission],
            "created_at": iso(inv.created_at),
            "expired": inv.expired,
            "url": f"{self.api}/user/repository_invitations/{inv.id}",
            "html_url": f"{self.root}/{inv.repo}/invitations",
        }

    def commit(
        self,
        repo: Repo,
        sha: str,
        message: str,
        author: str,
        email: str,
        date: str,
        parents: list[str],
    ) -> dict[str, Any]:
        a = f"{self.api}/repos/{repo.full_name}"
        person = {"name": author, "email": email, "date": date}
        return {
            "url": f"{a}/commits/{sha}",
            "sha": sha,
            "node_id": node_id("Commit", int(sha[:8], 16)),
            "html_url": f"{self.root}/{repo.full_name}/commit/{sha}",
            "comments_url": f"{a}/commits/{sha}/comments",
            "commit": {
                "url": f"{a}/git/commits/{sha}",
                "author": person,
                "committer": person,
                "message": message,
                "comment_count": 0,
                "tree": {"sha": "0" * 40, "url": f"{a}/git/trees/{'0' * 40}"},
                "verification": {
                    "verified": False,
                    "reason": "unsigned",
                    "payload": None,
                    "signature": None,
                    "verified_at": None,
                },
            },
            "author": None,
            "committer": None,
            "parents": [
                {
                    "sha": p,
                    "url": f"{a}/commits/{p}",
                    "html_url": f"{self.root}/{repo.full_name}/commit/{p}",
                }
                for p in parents
            ],
        }

    def actions_public_key(self, repo: Repo) -> dict[str, Any]:
        return {
            "key_id": repo.actions_key_id,
            "key": base64.b64encode(bytes(repo.actions_key.public_key)).decode(),
        }

    def actions_variable(self, repo: Repo, name: str) -> dict[str, Any]:
        """GET /repos/{owner}/{repo}/actions/variables/{name} (actions-variable)."""
        value, created, updated = repo.actions_variables[name]
        return {
            "name": name,
            "value": value,
            "created_at": iso(created),
            "updated_at": iso(updated),
        }

    # --- webhooks ------------------------------------------------------------------------

    def org_simple(self, org: User) -> dict[str, Any]:
        a = f"{self.api}/orgs/{org.login}"
        return {
            "login": org.login,
            "id": org.id,
            "node_id": node_id("Organization", org.id),
            "url": a,
            "repos_url": f"{a}/repos",
            "events_url": f"{a}/events",
            "hooks_url": f"{a}/hooks",
            "issues_url": f"{a}/issues",
            "members_url": f"{a}/members{{/member}}",
            "public_members_url": f"{a}/public_members{{/member}}",
            "avatar_url": f"{self.root}/avatars/u/{org.id}?v=4",
            "description": None,
        }

    def installation_simple(self, inst: Installation) -> dict[str, Any]:
        return {"id": inst.id, "node_id": node_id("Integration::Installation", inst.id)}

    def member_event(
        self,
        action: str,
        repo: Repo,
        member: User,
        sender: User,
        inst: Installation,
        permission: str | None,
    ) -> dict[str, Any]:
        """``member`` webhook: added (a user accepted the invitation), edited, removed."""
        payload: dict[str, Any] = {
            "action": action,
            "member": self.simple_user(member),
            "repository": self.repository_webhooks(repo),
            "organization": self.org_simple(self.state.get_org(repo.owner)),
            "sender": self.simple_user(sender),
            "installation": self.installation_simple(inst),
        }
        if action == "added" and permission:
            payload["changes"] = {
                "permission": {
                    "to": LEGACY_PERMISSION[permission]
                    if LEGACY_PERMISSION[permission] in ("read", "write", "admin")
                    else "write"
                },
                "role_name": {"to": LEGACY_PERMISSION[permission]},
            }
        return payload

    def organization_event(
        self,
        action: str,
        org: User,
        user: User,
        sender: User,
        inst: Installation,
        role: str = "member",
    ) -> dict[str, Any]:
        """``organization`` webhook: member_added, member_removed, member_invited."""
        payload: dict[str, Any] = {
            "action": action,
            "organization": self.org_simple(org),
            "sender": self.simple_user(sender),
            "installation": self.installation_simple(inst),
        }
        if action == "member_invited":
            payload["invitation"] = {
                "id": self.state.next_id(),
                "node_id": node_id("OrganizationInvitation", user.id),
                "login": user.login,
                "email": None,
                "role": "direct_member",
                "created_at": iso(user.created_at),
                "failed_at": None,
                "failed_reason": None,
                "inviter": self.simple_user(sender),
                "team_count": 0,
                "invitation_teams_url": f"{self.api}/organizations/{org.id}/invitations/0/teams",
            }
            payload["user"] = self.simple_user(user)
        else:
            payload["membership"] = {
                "url": f"{self.api}/orgs/{org.login}/memberships/{user.login}",
                "state": "active",
                "role": role,
                "organization_url": f"{self.api}/orgs/{org.login}",
                "user": self.simple_user(user),
            }
        return payload


def error_body(
    status: int, message: str, errors: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """GitHub's error JSON: basic-error (with ``status``) or validation-error (with ``errors``)."""
    body: dict[str, Any] = {"message": message, "documentation_url": "https://docs.github.com/rest"}
    if errors is not None:
        body["errors"] = errors
    else:
        body["status"] = str(status)
    return body
