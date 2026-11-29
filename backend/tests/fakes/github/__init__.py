"""A fake GitHub for tests and the local dev stack: REST endpoints, git over smart HTTP, webhooks.

Promoted from the E02.S3 spike (ADR-004). Only the endpoints PathCreators uses are implemented.
Their JSON follows GitHub's REST description: ``tests/unit/test_fake_github_conformance.py``
validates the responses against the githubkit models generated from
https://github.com/github/rest-api-description. It never talks to the real GitHub.

- ``state``    in-memory model: users, orgs, the App and its installation, repos,
               invitations, Actions secrets, limits and injected faults
- ``shapes``   REST/webhook JSON built from the state
- ``gitstore`` bare repositories on disk and "generate from template"
- ``hooks``    webhook signing (HMAC-SHA256, like GitHub) and delivery
- ``server``   ``create_app()``: the FastAPI app (REST under ``/api/v3``, git under
               ``/{owner}/{repo}.git``, test controls under ``/_fake``)
- ``testing``  ``running_fake_github()``: start it on a free port for a test
- ``__main__`` ``uv run python -m tests.fakes.github``: serve it for the local dev stack

Test controls (not GitHub): ``POST /_fake/users`` adds a person, ``POST
/_fake/users/{login}/rename`` renames one (the id stays), ``POST /_fake/faults`` injects rate
limits or server errors, ``POST /_fake/limits`` changes the limits, ``POST
/_fake/transfers/{repo_id}/accept`` accepts a transfer that waits for the new owner.

After the event (E13.S2): ``PATCH /repos/{owner}/{repo}`` archives (pushes are then refused),
``POST /repos/{owner}/{repo}/transfer`` moves a repository to a person (collaborators with write
access come along), ``GET /repositories/{id}`` finds it by id while the App can still see it.

Deploy runs (E10.S2): ``GET /repos/{owner}/{repo}/actions/runs/{id}/attempts/{n}/jobs`` lists a
run's jobs and ``GET /repos/{owner}/{repo}/actions/jobs/{id}/logs`` redirects to a one-minute
download link, as GitHub does (both need the App's Actions read permission). Record a run with
``POST /_fake/repos/{owner}/{repo}/actions/runs`` or ``FakeGitHub.add_run``.
"""

from tests.fakes.github.state import FakeGitHubState, Limits
from tests.fakes.github.testing import FakeGitHub, running_fake_github

__all__ = ["FakeGitHub", "FakeGitHubState", "Limits", "running_fake_github"]
