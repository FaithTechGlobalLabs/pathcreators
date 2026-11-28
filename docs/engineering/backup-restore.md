# Platform database: backups and restore

The platform database holds events, teams, users and usage (DATA-04). It is protected in two layers.

| Layer | Where | How often | Restores to |
| --- | --- | --- | --- |
| **DO managed backups** | DigitalOcean, automatic | Daily, plus 7 days of point-in-time recovery (PITR) | A **new** cluster, at any second in the window |
| **Logical dumps** (`scripts/db-backup.sh`) | A file you keep | When you run it: before risky migrations, before an event, on a schedule | Any database, including another environment |

## Commands

These use the current `KUBECONFIG`. `just db-backup` and `just db-restore-drill` target local staging.

```sh
scripts/db-backup.sh backup [--out file.dump]         # pg_dump -Fc → .run/backups/ (git-ignored)
scripts/db-backup.sh restore file.dump --into newdb   # into a new database, side by side
scripts/db-backup.sh restore file.dump --in-place --yes   # over the platform DB
scripts/db-backup.sh psql "select …"                  # SQL as the app user
just db-restore-drill                                  # the drill below
```

The commands run inside a short-lived `postgres:16-alpine` helper pod. It mounts `pathcreators-infra` and reads `database_url`, so no password ever reaches your machine. The same commands therefore work on DigitalOcean.

## The drill

`scripts/db-restore-drill.sh` proves that a backup brings back exactly the data written before it:

1. Write marker A to a drill table.
2. Take a backup.
3. Write marker B and delete marker A. This stands for data written after the backup, plus a loss.
4. Restore the backup, either into a scratch database (the default) or over the platform DB (`--in-place`, k3d only).
5. Check that marker A is back, marker B is absent and the Alembic revision matches.
6. Clean up.

It exits non-zero if any check fails. Last run on local staging, 2026-11-28: both modes **PASSED** in about 3 s. Run it after any change to the backup scripts, and once per pilot before an event.

## Go live: restoring on DigitalOcean

**Logical dump** (any time):

1. Run `scripts/db-backup.sh backup` with `KUBECONFIG` pointing at the cluster.
2. Store the file outside the cluster, for example in a private Spaces bucket.
3. Restoring into a new database needs a user with `CREATEDB`. Use `doadmin` from the control panel, or restore `--in-place`.

**Point-in-time recovery** (the database is damaged and you need it back at a time T):

1. In the control panel, open Databases → `pathcreators-staging-platform` (or the production one) → *Backups* → *Restore from backup*, and choose the time T. DigitalOcean creates a **new** cluster, which takes about 10–30 minutes depending on size.
   Or with Terraform: in `do-databases`, add a `backup_restore { database_name = "<old cluster>", backup_created_at = "<T>" }` block to a new cluster resource.
2. Restrict the new cluster to the DOKS cluster: Settings → Trusted sources → the Kubernetes cluster.
3. Point the app at it. Update `platform_db` in `10-infra` (for example by importing the new cluster in place of the old one), then `terraform apply` `20-cluster` to rewrite `pathcreators-infra`. For a faster switch, edit the Secret directly with `kubectl -n pathcreators-system edit secret pathcreators-infra` and set `database_url`.
4. `kubectl -n pathcreators-system rollout restart deploy`, then run `scripts/smoke-test.sh https://<host>`.
5. Once the app works, delete the old cluster.

Rehearse PITR once on staging before the pilot. The restore is free; the new cluster is billed while it exists.
