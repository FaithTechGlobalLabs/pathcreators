<div align="center">

<img src="docs/readme/logo.svg" width="88" height="88" alt="PathCreators logo: a black P on a yellow tile">

# PathCreators

**Everything a team needs for a FaithTech build night, ready before they arrive.**

A toolbox for people who give their time to build technology for God's kingdom:<br>
Claude on every builder's laptop, a place to ship, and a calm console for the organisers.

[![Licence: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/licence-PolyForm_Noncommercial_1.0.0-FFD900?style=flat-square)](LICENSE.md)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](backend/)
[![React 19](https://img.shields.io/badge/React-19-149ECA?style=flat-square&logo=react&logoColor=white)](frontend/)
[![Go 1.27](https://img.shields.io/badge/Go-1.27-00ADD8?style=flat-square&logo=go&logoColor=white)](cli/)
[![Kubernetes](https://img.shields.io/badge/Kubernetes-Helm-326CE5?style=flat-square&logo=kubernetes&logoColor=white)](infra/)
[![4,451 automated tests](https://img.shields.io/badge/tests-4%2C451-2EA043?style=flat-square)](#built-with-ai-by-volunteers)

[**User guide**](https://staging.pathcreators.estephanbe.com/guide/) &nbsp;·&nbsp;
[**How it was built**](https://staging.pathcreators.estephanbe.com/how-this-was-built) &nbsp;·&nbsp;
[**Quick start**](#quick-start)

<br>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/hero-dark.png">
  <img src="docs/readme/hero-light.png" width="100%" alt="The PathCreators home page: 'Your build night toolbox, ready before you arrive', with a team card listing Creator, a repository, a live web address, a database and a Miro board.">
</picture>

</div>

## Why PathCreators

People who give up an evening to build for God's kingdom often lose the first hours to setup: a download here, a sign-up there, a payment form, a deploy that won't work. Some arrive knowing their tools well; some have never built anything. And organisers rarely know who is coming or what each team needs.

PathCreators sets every team up the same way, before the night starts. It is part of FaithTech's [Pathfinder](https://pathfinder.faithtech.com) ecosystem and hands each team:

- **Creator**, a terminal app that runs Claude Code with the team's AI access, so nobody needs an AI account or key of their own;
- **an AI gateway** in between, with a budget for each team and an access window that opens and closes with the event;
- **a GitHub repository** with CI/CD, where every push to `main` goes live at the team's own web address;
- **a Kubernetes pod and a database** for each team;
- **design inspiration** from real app screens, and **a Miro board** for the brainstorm;
- **a web app and a console** to register, prepare, ask for help and close the night cleanly.

PathCreators doesn't replace any of these tools. It is the layer that gives teams access, meters it fairly, and takes it back when the night is over.

## What's inside

<table>
<tr>
<td width="50%" valign="top">

### For builders

- **Creator** on your laptop: `creator login`, `creator setup`, then Claude Code with FaithTech's skill and plugin
- Your team's repository cloned and ready to commit
- Push to `main` and the app deploys, with its deploy history on the team page
- Your team's AI budget, always in view
- Design inspiration from Mobbin, searched from Claude Code

</td>
<td width="50%" valign="top">

### For team leaders and members

- Register a team and invite people by email or a join link
- Mark who builds with Creator and who designs, researches, writes or tests
- A 3-minute intake: what you bring, your laptop, your GitHub username
- A team page with the app, the AI budget and a setup checklist
- **Get help** reaches the organisers, with your team's setup attached

</td>
</tr>
<tr>
<td width="50%" valign="top">

### For organisers

- Create events with an AI access window, team budgets and spend caps
- Approve or reject teams, with a reason they can act on
- A console overview: **Needs attention**, **Who is coming**, help requests and spend
- AI controls: pause a team or a builder, raise a quota, close early or keep open longer
- An audit log, and a close-out that signs builders out and makes repositories read-only

</td>
<td width="50%" valign="top">

### For admins

- People and roles, invite links and password reset links
- AI providers in one pool: Anthropic API keys and Claude through cloud providers, with tiers and failover
- Keys to rotate or retire, and model prices you can schedule ahead
- Routing and capacity checks for each event
- System status at a glance

</td>
</tr>
</table>

Every role has a full **user guide**, with a tutorial for a whole build night, how-to guides, reference pages and explanations. Read it in the app at [`/guide`](https://staging.pathcreators.estephanbe.com/guide/) or in this repository at [`docs/guide/`](docs/guide/README.md).

## A look around

<table>
<tr>
<td width="50%" valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/team-dark.png">
  <img src="docs/readme/team-light.png" width="100%" alt="A team page: the next step, the app's deploy status, the AI budget, AI access and the setup checklist.">
</picture>
<p align="center"><b>The team page</b><br><sub>The next step, the app, the AI budget and the checklist.</sub></p>
</td>
<td width="50%" valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/console-dark.png">
  <img src="docs/readme/console-light.png" width="100%" alt="The organiser console overview: teams, approvals, open help, AI spend, alerts, teams that need attention and recent activity.">
</picture>
<p align="center"><b>The organiser console</b><br><sub>What needs you tonight, and what changed lately.</sub></p>
</td>
</tr>
<tr>
<td width="50%" valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/gateway-dark.png">
  <img src="docs/readme/gateway-light.png" width="100%" alt="The AI gateway admin page on its Prices tab: a price per million tokens for each Claude model, with when it takes effect.">
</picture>
<p align="center"><b>The AI gateway</b><br><sub>Upstreams, keys, prices and capacity, set by admins.</sub></p>
</td>
<td width="50%" valign="top">
<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/readme/phone-dark.png">
  <img src="docs/readme/phone-light.png" width="100%" alt="Three phone screens: a team page, the Get help form, and the organisers' list of help requests.">
</picture>
<p align="center"><b>On a phone</b><br><sub>The team page, asking for help, and the organisers' help queue.</sub></p>
</td>
</tr>
</table>

<sub>Screenshots show demo data only.</sub>

## How a build night works

```mermaid
flowchart TB
    subgraph before ["Before the night"]
        direction LR
        register["Register a team"] --> intake["Everyone fills in the intake"]
        intake --> approve["The organiser approves"]
        approve --> ready["Repository, hosting space and database ready"]
    end
    subgraph night ["On the night"]
        direction LR
        build["Build with Claude in Creator"] --> deploy["Push to main and the app goes live"]
        deploy --> help["Ask for help when stuck"]
    end
    subgraph after ["After the night"]
        direction LR
        close["Close-out: AI stops, repositories become read-only"]
    end
    before --> night --> after
    classDef accent fill:#FFD900,stroke:#000000,color:#000000
    class build accent
```

AI access opens up to 7 days early, so builders can set up at home, and every request counts against the team's shared budget. When the window closes, Claude Code stops answering, code already pushed is safe, and for 30 days the team leader can move the repository to their own GitHub account. [Read the full story of a build night](docs/guide/explanation/how-a-build-night-works.md).

## Built with AI, by volunteers

PathCreators is a gift, built by volunteers with AI agents. People brainstormed it, wrote the brief and directed the work; AI agents (Claude) wrote, reviewed and tested the code, many of them at once. We share the numbers to encourage others: a small group can now build useful tools for the Church and the people it serves.

<table>
<tr>
<td align="center" width="25%"><h3>221,895</h3><sub>lines of code</sub></td>
<td align="center" width="25%"><h3>4,451</h3><sub>automated tests</sub></td>
<td align="center" width="25%"><h3>55 of 55</h3><sub>user stories delivered</sub></td>
<td align="center" width="25%"><h3>15 of 15</h3><sub>epics delivered</sub></td>
</tr>
<tr>
<td align="center"><h3>1,796</h3><sub>engineer-hours in the plan's estimate</sub></td>
<td align="center"><h3>≈16 weeks</h3><sub>planned for a team of engineers</sub></td>
<td align="center"><h3>8.7 days</h3><sub>from the first commit to the last</sub></td>
<td align="center"><h3>≈10×</h3><sub>sooner than planned, by the calendar</sub></td>
</tr>
</table>

<details>
<summary><b>About these numbers</b></summary>

<br>

- **Code:** 122,278 lines of product code and 99,617 lines of tests, in 13 languages. Blank lines, comments, documentation, generated code, lockfiles and test data are left out.
- **Tests:** 2,609 backend (pytest), 1,061 web app (Vitest), 514 browser on desktop and phone (Playwright) and 267 Creator CLI (go test). They are counted by listing each suite, not by running it.
- **Along the way:** 239 commits on `main` and 25 security findings fixed.
- **Time:** the estimate is the plan's own total, 224.5 engineer-days at 8 hours a day. Elapsed time includes pauses for usage limits and a handover to another machine. The comparison is calendar time only; it never sets hours of engineering against hours on the clock.
- Counted on 7 December 2026 by `just build-stats` ([`scripts/build_stats.py`](scripts/build_stats.py) has the rules).

</details>

See the whole story, with who did what, on the [How this was built](https://staging.pathcreators.estephanbe.com/how-this-was-built) page.

## Quick start

Needs Docker, [just](https://just.systems), [uv](https://docs.astral.sh/uv/), Node 22 + pnpm 9, Go 1.27 and gitleaks. Works on Linux and macOS (stock bash 3.2 is fine); on Windows use WSL 2.

```sh
just up              # Postgres, Redis, Mailpit, the API and the web app
```

Open <http://127.0.0.1:58173>: it shows **API: healthy · DB: connected**. `just down` stops everything.

`just lint` and `just test` must pass before you open a pull request.

<details>
<summary><b>More: secret scanning, numbers and the full setup</b></summary>

<br>

- `just up` and `just test` also switch on the gitleaks pre-commit hook for your clone (`just install-hooks` does it on its own), so secrets are blocked before they reach a commit.
- Secrets live only in `./.secrets/` (git-ignored). [`config/`](config/) holds the secrets manifest, with names only. See implementation-plan §6.
- `just build-stats` recounts the numbers on the How this was built page.
- Every step, port and helper: [`docs/engineering/local-development.md`](docs/engineering/local-development.md).

</details>

## Where to start

- **User guide, by role:** [`docs/guide/`](docs/guide/README.md)
- **Plan and progress:** [`docs/plan/index.md`](docs/plan/index.md)
- **Requirements:** [`docs/requirements-v2.md`](docs/requirements-v2.md)
- **How the work is split between parallel agents:** [`docs/plan/dependencies.md`](docs/plan/dependencies.md)
- **Engineering conventions and extension points:** [`docs/engineering/`](docs/engineering/README.md)
- **Delivery status:** [`docs/ops/status.md`](docs/ops/status.md)

## Repository layout

| Folder            | Contents                                                             |
| ----------------- | -------------------------------------------------------------------- |
| `backend/`        | Python package `pathcreators` (FastAPI api, worker, gateway)         |
| `frontend/`       | React + Vite + TypeScript web app and console                        |
| `cli/`            | Creator, the Go terminal app (`creator`)                             |
| `creator-plugin/` | FaithTech Claude Code plugin                                         |
| `skill/`          | FaithTech skill                                                      |
| `templates/`      | Starter repo for teams                                               |
| `infra/`          | Terraform and Helm                                                   |
| `config/`         | Committed configuration, including the secrets manifest (names only) |
| `scripts/`        | Dev stack, deploy, CI and build-numbers tooling                      |
| `spikes/`         | Throwaway experiments (not product code)                             |
| `docs/`           | User guide, requirements, plan, ADRs, brand, ops                     |

## Thanks

> "Freely you have received; freely give." (Matthew 10:8)

PathCreators is a gift to the FaithTech community, shared freely for anyone who builds technology to serve people and the Church.

It began at a FaithTech hackathon, where a small team (Kristaps Kujres, John Issac, Mark Agaibi and Bisharah Estephan) brainstormed the idea and wrote the brief that shaped everything here. FaithTech's Pathfinder platform, and its call to build redemptive technology, gave it its purpose and its look. Bisharah volunteered to build it, with AI agents (Claude) writing, reviewing and testing the code, and people from the FaithTech community tested it and made it better.

**The hackathon team on GitHub**

| | |
| --- | --- |
| Kristaps Kujres | `@github-username` · *placeholder: Kristaps, please open a pull request to add yours* |
| John Issac | `@github-username` · *placeholder: John, please open a pull request to add yours* |
| Mark Agaibi | `@github-username` · *placeholder: Mark, please open a pull request to add yours* |
| Bisharah Estephan | [@estephanbe](https://github.com/estephanbe) |

If it helps you, use it, improve it and pass it on. Every contribution is welcome.

*Soli Deo gloria.*

## License

Free for noncommercial use under the [PolyForm Noncommercial License 1.0.0](LICENSE.md): personal use, nonprofits, charities, churches, schools and research are all welcome. Selling it, or using it for commercial purposes, isn't permitted.
