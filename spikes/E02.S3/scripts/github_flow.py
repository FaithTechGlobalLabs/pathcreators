"""Scripted ADR-004 demo against the running fake GitHub (spike.sh github EVENT TEAM...).

For each team: validate the members' usernames, create the repo from the template, wire the
deploy workflow (Actions secrets: the deploy ServiceAccount's kubeconfig and the registry),
invite the members as outside collaborators with write access, let them accept, show the
signed ``member`` webhooks the receiver verified, then one member pushes to main.
No secret value is printed.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from pc_github import GitHubAppClient, GitHubAppSettings

MEMBERS = {
    "lumen": ["alice-lumen", "ben-pcdemo-x9"],
    "orbit": ["chloe-orbit", "dan-orbit"],
}
UNKNOWN = "no-such-builder-zz"


def run_git(*args: str, cwd: Path | None = None) -> str:
    env = {
        **os.environ,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
    }
    return subprocess.run(
        ["git", "-c", "credential.helper=", *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


async def team_flow(
    client: GitHubAppClient,
    ctl: httpx.Client,
    receiver: str,
    event: str,
    team: str,
    run_dir: Path,
    users: dict,
) -> dict:
    team_state = Path(os.environ["SPIKE_RUN"]) / "teams" / f"{event}-{team}"
    repo = (team_state / "repo").read_text().strip()  # collision-free name from names.sh
    members = MEMBERS.get(team, [f"{team}-builder-1", f"{team}-builder-2"])
    print(f"\n== {team}: repo {client.org}/{repo}")

    print("   usernames (INT-02):")
    for login in [*members, UNKNOWN]:
        found = await client.validate_username(login)
        print(
            f"     {login:<22} {'valid, id ' + str(found.id) if found else 'NOT FOUND (blocks the intake step)'}"
        )

    created = await client.create_repo_from_template(
        repo, description=f"PathCreators team {team} ({event})"
    )
    head = await client.wait_until_populated(repo)
    print(
        f"   repo created={created.created} private={created.private} from template; head {head[:12]} 'Initial commit'"
    )
    again = await client.create_repo_from_template(repo)
    print(f"   re-run is idempotent: created={again.created}, same id={again.id == created.id}")

    wiring = {
        "PC_KUBECONFIG": (team_state / "deploy-kubeconfig").read_text(),
        "PC_REGISTRY": f"127.0.0.1:{os.environ['PC_STAGING_REGISTRY_PORT']}",
        "PC_REGISTRY_PULL": f"k3d-{os.environ['PC_STAGING_CLUSTER']}-registry:{os.environ['PC_STAGING_REGISTRY_PORT']}",
        "PC_TEAM": team,
    }
    for name, value in wiring.items():
        await client.set_actions_secret(repo, name, value)
    print(f"   Actions secrets set (sealed-box encrypted): {', '.join(wiring)}")

    before = len(httpx.get(f"{receiver}/events").json())
    for login in members:
        res = await client.invite(repo, login)
        users[login]["invitation"] = res.invitation_id
        print(
            f"   invite {login:<14} -> {res.status} (invitation {res.invitation_id}); status {await client.access_status(repo, login)}"
        )

    for login in members:
        r = httpx.patch(
            f"{client.settings.api_url}/user/repository_invitations/{users[login]['invitation']}",
            headers={"Authorization": f"token {users[login]['token']}"},
        )
        r.raise_for_status()
    deadline = time.time() + 10
    events = []
    while time.time() < deadline:
        events = [
            e
            for e in httpx.get(f"{receiver}/events").json()[before:]
            if e.get("repo_full_name") == f"{client.org}/{repo}"
        ]
        if len(events) >= len(members):
            break
        time.sleep(0.1)
    for e in events:
        print(
            f"   webhook member.{e['kind']:<9} {e['user_login']:<14} id {e['user_id']} role {e['role']} (delivery {e['delivery'][:8]}…, HMAC-SHA256 verified)"
        )
    for login in members:
        print(f"   status {login:<14} -> {await client.access_status(repo, login)}")

    # A member pushes to main: the trigger for the deploy workflow.
    pusher = members[0]
    with tempfile.TemporaryDirectory(prefix="pc-e02s3-") as tmp:
        work = Path(tmp) / "w"
        url = created.clone_url.replace("://", f"://{pusher}:{users[pusher]['token']}@", 1)
        run_git("clone", "--quiet", url, str(work))
        readme = work / "README.md"
        readme.write_text(readme.read_text() + f"\nTeam {team} was here.\n")
        run_git("add", "README.md", cwd=work)
        run_git(
            "-c",
            f"user.name={pusher}",
            "-c",
            f"user.email={pusher}@users.noreply.invalid",
            "commit",
            "--quiet",
            "-m",
            "Say hello",
            cwd=work,
        )
        run_git("push", "--quiet", "origin", "HEAD:main", cwd=work)
        sha = run_git("rev-parse", "HEAD", cwd=work).strip()
    print(f"   {pusher} pushed {sha[:12]} to main as themself (write access works)")

    outsider = users[MEMBERS["orbit" if team == "lumen" else "lumen"][0]]
    with tempfile.TemporaryDirectory(prefix="pc-e02s3-") as tmp:
        url = created.clone_url.replace("://", f"://{outsider['login']}:{outsider['token']}@", 1)
        try:
            run_git("clone", "--quiet", url, str(Path(tmp) / "x"))
            print(f"   FAIL: {outsider['login']} could clone a repo they are not a collaborator on")
        except subprocess.CalledProcessError:
            print(
                f"   {outsider['login']} (other team) cannot clone it: private repo, not a collaborator (GIT-06)"
            )
    return {
        "repo": f"{client.org}/{repo}",
        "members": members,
        "accepted_events": len(events),
        "head": sha,
    }


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--event", required=True)
    p.add_argument("teams", nargs="+")
    p.add_argument("--org", default="faithtech-sandbox")
    args = p.parse_args()

    run_dir = Path(os.environ["SPIKE_RUN"])
    api = f"http://127.0.0.1:{os.environ['PC_FAKE_GITHUB_PORT']}"
    receiver = f"http://127.0.0.1:{os.environ['PC_WEBHOOK_RECEIVER_PORT']}"
    settings = GitHubAppSettings.from_secrets_dir(
        run_dir / "fakegh" / "secrets", org=args.org, api_url=f"{api}/api/v3"
    )
    print(f"GitHub App {settings!r}")
    print(
        f"secrets read from files: {', '.join(('github_app_id', 'github_app_private_key', 'github_webhook_secret'))}"
    )
    client = GitHubAppClient(settings, mutation_interval=0.2)

    ctl = httpx.Client(base_url=api, timeout=10)
    users: dict[str, dict] = {}
    for team in args.teams:
        for login in MEMBERS.get(team, [f"{team}-builder-1", f"{team}-builder-2"]):
            users[login] = ctl.post("/_fake/users", json={"login": login}).json()
    summary = [
        await team_flow(client, ctl, receiver, args.event, t, run_dir, users) for t in args.teams
    ]
    deliveries = ctl.get("/_fake/deliveries").json()
    print(
        f"\nfake GitHub delivered {len(deliveries)} webhooks; receiver answered: {sorted({d['status_code'] for d in deliveries})}"
    )
    (run_dir / "github-summary.json").write_text(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
