"""A fake GitHub for tests and local demos: REST endpoints, git over smart HTTP, webhooks.

Only the endpoints PathCreators uses are implemented. Their JSON follows GitHub's REST
description (``tests/test_fake_conformance.py`` validates every response against the
githubkit models generated from https://github.com/github/rest-api-description).

Layout (meant to move as a package to a shared test-fakes location in E07.S2):

- ``state``    in-memory model: users, orgs, the App and its installation, repos,
               invitations, Actions secrets, limits and injected faults
- ``shapes``   REST/webhook JSON built from the state
- ``gitstore`` bare repositories on disk and "generate from template"
- ``hooks``    webhook signing (HMAC-SHA256, like GitHub) and delivery
- ``server``   ``create_app()``: the FastAPI app (REST under ``/api/v3``, git under
               ``/{owner}/{repo}.git``, test controls under ``/_fake``)
- ``testing``  ``running_fake_github()``: start it on a free port for a test or a demo
"""

from fakegithub.state import FakeGitHubState, Limits

__all__ = ["FakeGitHubState", "Limits"]
