# Go-live checklist

**Owner:** orchestrator · **Last updated:** 2026-11-28

Under [ADR-011](../adr/ADR-011-autonomous-local-first-delivery.md), every story is built and verified against local stand-ins. This page lists everything a person with the owner's accounts must do to go live.

Each row says:
- what to provide
- where to put it (secret file names under `.secrets/` locally, or the same names as Kubernetes secret files in a cluster)
- the command that switches PathCreators from the stand-in to the real thing

**Rules:**
- Secret values are never written here, in a chat or in git. Only the file **names** appear here.
- Every item here needs the owner's accounts or money, or contacts a vendor or a person, so agents never do them.

## 1. Accounts and infrastructure

| # | Item | Stand-in used for "done-locally" | To go live |
| --- | --- | --- | --- |
| G-1 | Repo remote (H1) | Local bare repo `/home/bisharah/ITC/faithtech/pc-remote.git` | Create the GitHub repo. Then run `git remote set-url origin <url> && git push -u origin main`. |
| G-2 | DigitalOcean account with billing (H3; spends money) | k3d cluster `pc-e01s2` applied by `infra/terraform/envs/local` | Put tokens in `.secrets/digitalocean_token`, `.secrets/digitalocean_dns_token`, `.secrets/do_spaces_access_key_id` and `.secrets/do_spaces_secret_access_key`. Create private, versioned state buckets (`pathcreators-tfstate`, plus a separate one for production) and copy `backend.hcl.example` to `backend.hcl`. Apply `envs/staging/10-infra`, then `20-cluster`, exactly as `docs/engineering/infrastructure.md` lists. |
| G-3 | Domain and DNS (H4) | `*.staging.pathcreators.localtest.me` with a local CA | FaithTech delegates `staging.pathcreators.faithtech.com` (and production) to ns1–3.digitalocean.com. Set `acme_email` and `TF_VAR_dns01_digitalocean_token` for the cert-manager DNS-01 issuer. |
| G-4 | GitHub Actions for CI/CD (needs G-1) | `just ci`, `just deploy-local-staging`, and the post-receive hook script (not installed) | Set the variable `DO_REGISTRY` and the secret `DIGITALOCEAN_ACCESS_TOKEN`. Create environments `staging` and `production`, each with `DOKS_CLUSTER`, `APP_HOST` and the `PC_*` secrets. See `docs/engineering/ci-cd.md`. Optionally set `control_plane_allowed_cidrs`. |

## 2. Vendors and upstreams

| # | Item | Stand-in | To go live |
| --- | --- | --- | --- |
| G-23 | Anthropic Console org, a PathCreators workspace with a spend limit, and API keys (H5; spend needs owner approval) | Mock Anthropic upstreams (E02.S1 spike, then the E06 gateway) | Create the workspace and keys. Register each key as an upstream (type `anthropic_api`) in the admin UI (E12.S4), or locally in `.secrets/anthropic_api_key`. Run the GW-15 capability test against it before the first event. |
| G-24 | Cloud-provider Claude and other LLM server providers (optional tiers) | Mock OpenAI-compatible upstream through translation (E02.S1) | Add the credentials as upstreams (types `cloud_claude` and `other_provider`). Each provider stays disabled for an event until its GW-15 capability test passes. |
| G-20 | Mobbin Team/Enterprise plan and workspace API key (H9, costs money) | Fake Mobbin backend (`MOBBIN_MODE=fake`, E02.S2) | Put the key in `.secrets/mobbin_api_key` and set `MOBBIN_MODE=real`. Check it with `spikes/E02.S2` `client_demo.py`. |
| G-21 | Miro app and template board (ADR-007) | Fake Miro API (E08) | The FaithTech Miro admin installs the PathCreators Miro app and creates the template board. Put the token in `.secrets/miro_access_token`. Run the one-hour pilot check in ADR-007. If anonymous editing fails, switch the event to `miro_mode: frame_per_team`. |
| G-22 | Code-signing certificates (optional) | Checksum-verified scripted install with minisign-signed `SHA256SUMS` (ADR in `docs/vendor/code-signing.md`) | Only if the pilot shows managed devices or browser downloads causing warnings: order the certificates per `docs/vendor/code-signing.md` and add the signing secrets. The release pipeline then signs automatically. |

## 3. People and approvals

| # | Item | Stand-in | To go live |
| --- | --- | --- | --- |
| G-40 | FaithTech brand approval (E03.S1.T2, H7) | A plain "PathCreators" text wordmark. Draft lockups are not shipped. | Send `docs/brand/review-request.md` to FaithTech. Once a lockup is approved, replace the wordmark in the app shell (E03.S2) with it. |

## 4. Optional vendor emails

These are optional (ADR-010):
- Anthropic: `docs/ops/human-inputs.md` §3.1
- Mobbin: §3.2
- Pathfinder navigation link: §3.3
