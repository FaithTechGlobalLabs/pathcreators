# Team work after the event (E13.S2)

What happens to each team's repository, live app and database once its event closes (D-10,
CLS-02, CLS-03, M-9), and what builders and managers see of it.

## How it runs

The engine is in the orchestrator (zone orchestrator-core): `orchestrator/framework/close.py`
plans and runs the steps, `close_requests.py` records the leader's transfer and a manager's
retry, and `orchestrator/reconcilers/close_policy.py` holds the steps themselves.

1. E13.S1's cut-off (`access_closures`, `event.access_closed`) closes the event. The
   orchestrator's subscriber queues the event's teams, and the sweep finds any it missed.
2. Each team's job moves its environment to `Closed` (from any state but `Removing`), records a
   `team_closes` row and plans `team_close_steps` from `ClosePolicySettings`
   (`pathcreators.close_policy`, shared with the close reminders):

   | Step | Due | What |
   | --- | --- | --- |
   | `repo_archive` | at the close | read-only (archived) in the org |
   | `repo_transfer` | the leader asks within the offer; runs after a 24 h notice | moved to the requesting leader's own verified GitHub account |
   | `repo_offer_end` | 30 days after the event | the repository stays in the org, archived |
   | `database_dump` | at the close, again once the app is gone | `pg_dump`, checked with `pg_restore --list`, encrypted, stored privately |
   | `app_remove` | 14 days after the event | the route and the namespace (everything in it) are deleted |
   | `database_drop` | 30 days after the event | database, role and copy deleted, only with a verified copy |

   The periods count from the event's end (`ends_at`, or the AI window's close if later), as
   the close reminders say ("after the event"). `close_policy_database_keep_days` can't be
   shorter than `close_policy_app_keep_days`.

3. Every step is idempotent, retried with backoff, audited (`team_close.*`) and shown per team.
   After the last one the environment is `Archived`.

A closed event is never provisioned again. A removal under way at the close finishes; a team
without an environment but with a repository still gets it archived. A reopened event (an
extension after the cut-off) pauses the steps and un-archives the repository the close
archived; the next close archives it again and moves the timers.

**The database is never dropped without a copy.** A database that exists but is still being
set up or repaired at the close is not skipped: the copy retries, then fails visibly. The drop
needs a stored copy that decrypts and passes `pg_restore --list`; otherwise it fails and the
database stays until a person retries the copy from the close report.

**Repository transfers.** Only to the requesting leader's own verified GitHub account (by
GitHub id). Every member is emailed when the leader asks, and any member or the event's
managers can cancel during the 24-hour notice (team page or console). Anything short of
GitHub accepting the request re-archives the repository; a transfer GitHub hasn't finished
within a day (its requests expire) is given up and the repository archived again. A
repository is reported "transferred" only when GitHub accepted our request for that account
and the repository then left the org; one that left the org any other way is "missing", a
failure in the report.

**Residual risk.** "Verified" means GitHub confirmed the account exists and the leader typed
its name in the intake; it doesn't prove the leader owns it (there is no GitHub sign-in yet).
A leader who typed someone else's username could move the repository to that account. The
team-wide email and the 24-hour cancel window are the guard against that, and the audit log
records who asked and who cancelled.

**Copies at rest.** Each copy is encrypted with its own data key, sealed with
`credentials_master_key` (AES-256-GCM in 1 MiB frames, bound to its store key; rotation via
`credentials_master_key_previous`), and stored under `team_close_dump_dir` (absolute;
required in staging and production) in folders created 0700, files 0600. Copies above
`team_close_dump_max_mb` are refused. Nothing `pg_dump` prints is logged beyond a fixed short
reason. `team_closes` rows outlive their team and event (`SET NULL`), and the sweep deletes the
copies of closes whose team is gone.

## What people see

* Team page, section **Hosting and after the event** (`frontend/.../sections/hosting.tsx`):
  before the event, when the hosting is set up (it waits for the provisioning lead time);
  after it, the three outcomes with their dates, the leader's **Move it to my GitHub account**,
  anyone's **Cancel the move** during the notice, and each member's **Download the database**
  (a link for them only, valid `team_close_download_link_minutes`, usable once; only its hash
  is stored).
* Console, panel **Close report** (`frontend/.../panels/close-report.tsx`): every team's
  outcome and failures, a retry per failed step, a cancel for a pending move, and a CSV
  export.
* API: `api/team_close.py` (`/api/team-close/...`).

## Settings

The periods are in `ClosePolicySettings` (`PATHCREATORS_CLOSE_POLICY_*`); turning
`close_policy_enabled` off closes environments without doing anything to them. The mechanics
are `TeamCloseSettings` (`PATHCREATORS_TEAM_CLOSE_*`): dump store and folder, `pg_dump` path and
timeout, download link lifetime, how long a transfer may wait for the new owner, how often it is
checked.

## Go-live

* The GitHub App keeps **Administration: read and write** (archive, un-archive and transfer use
  it). Whether GitHub asks the leader to accept an org-to-person transfer is undocumented; the
  engine handles both (it waits up to a day).
* Set **`PATHCREATORS_TEAM_CLOSE_DUMP_DIR`** to an absolute folder the API and the worker share
  (a volume mounted in both), or implement `storage.DumpStore` for object storage (a private
  bucket).
* The worker needs the **`credentials_master_key`** secret mounted (it encrypts copies; the API
  decrypts downloads).
* The worker image needs **`pg_dump`** and **`pg_restore`** of the teams server's major
  version (or newer).

## Tests

`tests/db/test_team_close_demo.py` (the story demo), `tests/db/test_team_close.py` (the rules),
`tests/db/k8s/test_close_policy_k8s.py` (app removal on the local staging cluster),
`tests/unit/test_github_close.py` (the GitHub client against the fake GitHub).
