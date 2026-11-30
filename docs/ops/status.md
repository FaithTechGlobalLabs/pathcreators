BUILD COMPLETE

**Date:** 2026-11-30 · **Progress:** 100% ([`../plan/index.md`](../plan/index.md), effort-weighted: 54 of 55 stories and 223.5 of 224.5 ideal days before the orchestrator ticks E15.S3; 55 of 55 after) · **Production:** not live (needs the owner's accounts; see below)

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
| E01.S1 | A developer runs PathCreators locally with one command | `1e8ff81` |
| E01.S2 | Every merged change is checked and live on staging | `f8a39ca` |
| E02.S1 | We know builders can use Claude through our gateway | `40a8f1b` |
| E02.S2 | We know Mobbin can be shared from one organisation account | `d8f5307` |
| E02.S3 | We know a team can get a repo and a live app | `d26504f` |
| E02.S4 | We know how users sign in, brainstorm, and trust the installer | `bd10c8b` |
| E02.S5 | M0 go/no-go | `bc1f09d` |
| E03.S1 | We know Pathfinder's brand | `aba31c5` |
| E03.S2 | A participant sees a branded, accessible PathCreators shell | `d7c4f05` |
| E04.S1 | I sign in with my PathCreators account | `56786e2` |
| E04.S2 | An event manager sets up an event | `f8cbd18` |
| E04.S3 | A leader forms a team and invites members | `ef90b34` |
| E05.S1 | Members complete their intake and the leader adds the project summary | `e65fa4b` |
| E05.S2 | Members give a verified GitHub username in the intake | `b6292c5` |
| E05.S3 | The event manager knows who is coming; Procrastinate worker hosts outbox and orchestrator | `1cb0446` |
| E05.S4 | Event managers approve teams; domain-event outbox | `c68433b` |
| E06.S1 | A builder signs in from the terminal | `b7ff9c6` |
| E06.S2 | Claude Code works through PathCreators (AI gateway core, then builder tokens) | `846b5ec`, `1574c5c` |
| E06.S3 | Each team uses its fair share | `a8fbb41` |
| E06.S4 | Access follows the event window | `e74a5cc` |
| E06.S5 | My setup is safe, repeatable and reversible | `fca2e62` |
| E06.S6 | Builders work in Creator, the branded terminal | `ada45bd` |
| E06.S7 | Each request goes to the best available provider | `6f7e55c` |
| E07.S1 | An approved team gets its environment automatically | `1aaf237` |
| E07.S2 | The leader creates the repository and everyone is invited | `d3ab474` |
| E07.S3 | I get the team repo on my laptop | `8f71e3f` |
| E07.S4 | A push puts our app live | `9d9a42c` |
| E07.S5 | Our app uses its own database | `2e12029` |
| E07.S6 | Repo access follows team membership | `278a290` |
| E08.S1 | Each team has its own board | `24922f6` |
| E09.S1 | A new builder is guided by the FaithTech skill | `d667cdf` |
| E09.S2 | The skill is proven and approved | `6ebc738` |
| E10.S1 | Builders get design references inside Claude Code | `33005f0` |
| E10.S2 | Claude knows my team's environment | `73aa714` |
| E10.S3 | Participants browse design inspiration on the team page | `824b423` |
| E10.S4 | Inspiration and going live are one step each in Creator | `30f181d` |
| E11.S1 | My team page tells me what to do next | `165a3ae` |
| E11.S2 | I can get help when I'm stuck | `165d9a9` |
| E11.S3 | Everyone can use it | `3a97b8d` |
| E12.S1 | I see every team's readiness and usage | `77739df` |
| E12.S2 | Event managers act on a team from the console | `4be3c6d` |
| E12.S3 | Problems reach me before teams notice | `e372d85` |
| E12.S4 | Admins manage providers, models, prices and credentials | `5bd16d5` |
| E13.S1 | Access ends when the event ends | `3a16fb1` |
| E13.S2 | Nothing is kept longer than promised after an event | `dccac1d` |
| E13.S3 | No team exceeds its budget | `5506760` |
| E14.S1 | Teams can't reach each other | `54e8b02` |
| E14.S2 | The gateway stays fast under event load | `d5e5b4c` |
| E14.S3 | We see problems before teams do | `89acb7a` |
| E14.S4 | Creator is trusted on every supported OS | `710c46c` |
| E14.S5 | Personal data is handled responsibly | `0f76f53` |
| E14.S6 | Pre-pilot adversarial review | `1762206` |
| E15.S1 | Event staff can run an event from the runbook | `0745a91` |
| E15.S2 | The simulated pilot | `68501f8` |
| E15.S3 | We launch (this launch package) | branch `story/E15.S3-launch`, merged by the orchestrator |

**Also merged outside the stories:** security batch 1 (`0681f8d`) and batch 2 (`73b82f6`), and real DigitalOcean staging (`5bf861e`).

## History

Built on bosh (a Linux workstation) from 2026-11-28 to 30, and finished on this Mac on 2026-11-30.
