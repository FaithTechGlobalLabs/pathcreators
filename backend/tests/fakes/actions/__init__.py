"""A local stand-in for GitHub Actions: its OIDC token service and a runner for the template's
deploy workflow (E07.S4). Never talks to GitHub.

- ``oidc``    ``FakeActionsOidc``: signs identity tokens the way GitHub's token service does
              (RS256, GitHub's claim names, string-typed numbers) and serves its keys at
              ``/.well-known/jwks``. A run asks for a token at ``ACTIONS_ID_TOKEN_REQUEST_URL``
              with ``ACTIONS_ID_TOKEN_REQUEST_TOKEN``, exactly as on GitHub.
- ``runner``  ``run_workflow()``: runs a workflow file's steps on this machine, in order, with
              the run's secrets, variables and token service, honouring ``if:``
              (``always()``, ``startsWith(vars.X, '…')``) and the job status. ``uses:`` steps
              other than ``actions/checkout`` are refused, so the template can't quietly
              depend on something the stand-in doesn't run.
"""

from tests.fakes.actions.oidc import FakeActionsOidc, RunClaims
from tests.fakes.actions.runner import StepResult, WorkflowRun, run_workflow

__all__ = ["FakeActionsOidc", "RunClaims", "StepResult", "WorkflowRun", "run_workflow"]
