BUILD COMPLETE

**Date:** 2026-11-30 · **Progress:** 100% ([`../plan/index.md`](../plan/index.md), effort-weighted: 55 of 55 stories, 163 of 163 tasks, 224.5 of 224.5 ideal days) · **Production:** not live (needs the owner's accounts; see below)

# PathCreators delivery status (final)

| Read | For |
| --- | --- |
| [FINAL.md](FINAL.md) | The handover: what was built, how to run it, real staging, decisions, evidence, what is not done |
| [launch-checklist.md](launch-checklist.md) | The signed-off launch checklist: every line READY or BLOCKED-ON-OWNER |
| [go-live.md](go-live.md) | What the owner does to go live, starting with the [Order to go live](go-live.md#order-to-go-live) |

## Where it stands

- **Every story is merged** (table below), each reviewed by a fresh subagent and squash-merged after local CI ([ADR-011](../adr/ADR-011-autonomous-local-first-delivery.md)). "Done" means verified against local stand-ins, not live.
- **Real staging runs on DigitalOcean** at <https://staging.pathcreators.estephanbe.com> (gateway <https://gateway.staging.pathcreators.estephanbe.com>), verified on 2026-11-30 (go-live G-44).
- **Production is not live.** It needs a production DigitalOcean team, a domain, a GitHub org, an email provider and AI keys, which agents may not create. E15.S3 is done-locally on the orchestrator's definition: the launch checklist is complete and staging is verified as the production stand-in.
- **The pilot with real people** has not happened; the simulated pilot met every exit criterion ([retro](../pilot/retro.md), go-live G-45).

## Owner decisions in force

- [ADR-010](../adr/ADR-010-internal-use-upstreams-and-accounts.md): PathCreators is internal; an Anthropic API key pool plus other providers; no subscription seats; the shared Mobbin account; own sign-in.
- [ADR-011](../adr/ADR-011-autonomous-local-first-delivery.md): full autonomy, local-first delivery.
- A DigitalOcean account dedicated to PathCreators staging, with `staging.pathcreators.estephanbe.com` delegated to it (go-live G-44).

The orchestrator's own decisions are listed in [FINAL.md §5](FINAL.md#5-decisions).

## Merged stories

| Story | Title | Commit on `main` |
| --- | --- | --- |
| E01.S1 | A developer runs PathCreators locally with one command | `e6fcee6` |
| E01.S2 | Every merged change is checked and live on staging | `835cad6` |
| E02.S1 | We know builders can use Claude through our gateway | `d274079` |
| E02.S2 | We know Mobbin can be shared from one organisation account | `cd2ff5d` |
| E02.S3 | We know a team can get a repo and a live app | `9ab8c0c` |
| E02.S4 | We know how users sign in, brainstorm, and trust the installer | `35e19ae` |
| E02.S5 | M0 go/no-go | `3a2c67d` |
| E03.S1 | We know Pathfinder's brand | `d91e0ab` |
| E03.S2 | A participant sees a branded, accessible PathCreators shell | `4c942a7` |
| E04.S1 | I sign in with my PathCreators account | `267b409` |
| E04.S2 | An event manager sets up an event | `d8d12c4` |
| E04.S3 | A leader forms a team and invites members | `1f20c00` |
| E05.S1 | Members complete their intake and the leader adds the project summary | `52e601a` |
| E05.S2 | Members give a verified GitHub username in the intake | `3ad60e2` |
| E05.S3 | The event manager knows who is coming; Procrastinate worker hosts outbox and orchestrator | `fa41401` |
| E05.S4 | Event managers approve teams; domain-event outbox | `dec515b` |
| E06.S1 | A builder signs in from the terminal | `dc87211` |
| E06.S2 | Claude Code works through PathCreators (AI gateway core, then builder tokens) | `5e1da5c`, `a716775` |
| E06.S3 | Each team uses its fair share | `e486e77` |
| E06.S4 | Access follows the event window | `a33e4d0` |
| E06.S5 | My setup is safe, repeatable and reversible | `b215c0b` |
| E06.S6 | Builders work in Creator, the branded terminal | `043c57c` |
| E06.S7 | Each request goes to the best available provider | `923947c` |
| E07.S1 | An approved team gets its environment automatically | `48d935f` |
| E07.S2 | The leader creates the repository and everyone is invited | `6d2edbf` |
| E07.S3 | I get the team repo on my laptop | `d673733` |
| E07.S4 | A push puts our app live | `80e402d` |
| E07.S5 | Our app uses its own database | `e442bbd` |
| E07.S6 | Repo access follows team membership | `00b5581` |
| E08.S1 | Each team has its own board | `31745d0` |
| E09.S1 | A new builder is guided by the FaithTech skill | `013a45d` |
| E09.S2 | The skill is proven and approved | `47c686f` |
| E10.S1 | Builders get design references inside Claude Code | `cc0b71b` |
| E10.S2 | Claude knows my team's environment | `b861b97` |
| E10.S3 | Participants browse design inspiration on the team page | `e16107a` |
| E10.S4 | Inspiration and going live are one step each in Creator | `a5a08a0` |
| E11.S1 | My team page tells me what to do next | `f082b9a` |
| E11.S2 | I can get help when I'm stuck | `29a4670` |
| E11.S3 | Everyone can use it | `ada8137` |
| E12.S1 | I see every team's readiness and usage | `842e6f0` |
| E12.S2 | Event managers act on a team from the console | `52c918c` |
| E12.S3 | Problems reach me before teams notice | `f9721e6` |
| E12.S4 | Admins manage providers, models, prices and credentials | `3e9f833` |
| E13.S1 | Access ends when the event ends | `be300c7` |
| E13.S2 | Nothing is kept longer than promised after an event | `87f824b` |
| E13.S3 | No team exceeds its budget | `9642fc0` |
| E14.S1 | Teams can't reach each other | `1087540` |
| E14.S2 | The gateway stays fast under event load | `788cc08` |
| E14.S3 | We see problems before teams do | `28dd0e3` |
| E14.S4 | Creator is trusted on every supported OS | `05eb4b4` |
| E14.S5 | Personal data is handled responsibly | `4ba2a8d` |
| E14.S6 | Pre-pilot adversarial review | `32f3368` |
| E15.S1 | Event staff can run an event from the runbook | `b4ba93f` |
| E15.S2 | The simulated pilot | `b885610` |
| E15.S3 | We launch (this launch package) | branch `story/E15.S3-launch`, merged by the orchestrator |

**Also merged outside the stories:** security batch 1 (`eab6808`) and batch 2 (`d0fd469`), and real DigitalOcean staging (`6f50272`).

## History

Built on bosh (a Linux workstation) from 2026-11-28 to 30, and finished on this Mac on 2026-11-30.
