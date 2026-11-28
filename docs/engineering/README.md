# Engineering docs

How we build PathCreators. Read these before you open your first branch.

| Doc | What it covers |
| --- | --- |
| [conventions.md](./conventions.md) | Branching, commits, pull requests, review, secrets, parallel work, ADRs |
| [local-development.md](./local-development.md) | Getting the stack running on your machine |
| [extension-points.md](./extension-points.md) | How to add routers, routes, sections, panels, CLI steps and checks without editing shared files |
| [environments.md](./environments.md) | local, local-staging, staging and production: domains, config matrix, names |
| [ci-cd.md](./ci-cd.md) | CI jobs and `just ci`, the API contract check, CD to staging and production, go-live |
| [local-staging.md](./local-staging.md) | The k3d stand-in for DigitalOcean staging: start, stop, deploy |
| [infrastructure.md](./infrastructure.md) | Terraform layout, how it is checked, how to apply it for real |
| [backup-restore.md](./backup-restore.md) | Platform DB backups, the restore drill, DigitalOcean point-in-time recovery |
| [../adr/README.md](../adr/README.md) | Architecture decision records: when and how to write one |
| [PR template](../../.github/pull_request_template.md) | What every pull request must include |

Related plan documents (read-only for everyone except the orchestrator):

- [implementation-plan.md](../plan/implementation-plan.md): stack, repository layout, secrets, testing, Definition of Done
- [dependencies.md](../plan/dependencies.md): how work is dispatched to parallel agents, and the rules they follow
- [zones.md](../plan/zones.md): shared code areas and who may write them
- [handover-executor.md](../plan/handover-executor.md): the merge queue and when to stop and ask a human
