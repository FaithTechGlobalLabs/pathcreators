# Close-out: after AI access closes

What happens to each team's work after the event, what teams see, and what you check. Most of
it runs by itself; your job is to read the close report (**Console** → **Close-out**) and act on failures and disputes.

## The sequence

1. **AI access closes** at **AI access closes**, or when you press **Close AI access now**
   (which is final in the same way: only press it to end the event early).
   Builders' next prompt says *"event closed … Your code is safe in your team repo"*. They can
   still `git push`.
2. **An hour later** (the grace period) PathCreators cuts off every builder sign-in for the
   event and starts the close-out for every approved team:
   - the repository becomes **read-only** (archived) in FaithTech's GitHub org;
   - the database is **copied** (checked and encrypted);
   - the app stays online for demos and judging.
3. **During the next 30 days** the team leader may move the repository to their own GitHub
   account (below).
4. **14 days after the event** each app is removed.
5. **30 days after the event** each database and its copy are deleted, and the offer to move
   the repository ends (it stays read-only in FaithTech's org).

"After the event" counts from the event's **Ends** time, or from when AI access closed if that
was later. The 14 and 30 days are platform settings; confirm them with FaithTech before the
first event and make sure the privacy notice says the same.

A database is **never deleted without a working copy**. If the copy fails, the database stays
and the report shows the failure until someone retries.

## What teams see

The team page section **Hosting and after the event** shows three lines with dates:

- **Your code**: *"Your repository is read-only now and stays in FaithTech's GitHub. Your team
  leader can move it to their own GitHub account until …"*. The leader has **Move it to my
  GitHub account**; during the 24-hour notice anyone on the team has **Cancel the move**.
- **Your live app**: *"Your live app stays online until …, for demos and judging."*
- **Your app's data**: *"A copy of your app's database is ready … We delete the database and
  this copy on …, so download it before then."* Each member has **Download the database**:
  the link works once and only for a few minutes, so press it again for a new one.

## Repository moves

- Only the **leader** can ask, and only to the GitHub account they gave in their intake.
- Every member is emailed (*"<team>'s repository moves to <account> <date>"*) and the move
  waits **24 hours**. Any member, or you, can cancel in that time.
- After the 24 hours GitHub moves it. GitHub may email the leader to accept. If GitHub doesn't
  finish within a day, the move is dropped and the repository stays read-only in the org; the
  leader can ask again while the offer lasts.

**When to cancel.** If anyone on the team says the leader shouldn't take the repository (or the
username in the email isn't the leader's), cancel and talk to the team. PathCreators checks the
account exists but can't prove the leader owns it.

**How to cancel:** **Console** → **Close-out** → the team's row says **Moving to the leader**
and *Moves on … unless cancelled* → **Cancel the move**. The repository goes back to
**Read-only, offer open**. Nobody is emailed about the cancellation, so tell the team yourself.

## The close report

**Console** → **Close-out**. Check it the morning after, then weekly until 30 days.

- The top line: **No failures** (green) or **n with failures** (red), then *n of n teams
  finished · n repositories moved · n apps removed · n databases deleted*.
- One row per team: **Repository**, **App**, **Database**, **Problems**.

| Column | You may see |
| --- | --- |
| **Repository** | **Not closed yet**, **Being made read-only**, **Read-only, offer open**, **Moving to the leader**, **Moved to the leader**, **Kept read-only**, **No repository**, **Failed**, **Missing from the org** (a failure: platform team) |
| **App** | **Not closed yet**, **Still online**, **Removed**, **No app**, **Failed** |
| **Database** | **Not closed yet**, **Being copied**, **Copy offered**, **Deleted**, **No database**, **Failed** |
| **Problems** | **None**, or each failed step with its last error and a **Retry** button |

**A step failed.** Press **Retry** on it. If it fails again, send the platform team the step
name and the error line. Common causes: GitHub refused the change (GitHub App permissions),
the database copy failed (storage or tools on the worker).

**Export as CSV** downloads every team's outcome. Keep it with your event records; it is the
evidence that nothing was kept longer than promised.

## Reopening after the close

If you **Reopen AI access** after the close-out has started, the close-out pauses and
repositories become writable again. Builders must run `creator login` again. When AI access
closes again, the close-out restarts with new dates.

> **Before the first real event:** archive, transfer and the database copy were rehearsed with
> a fake GitHub and local storage only. They need the GitHub App's Administration permission,
> shared storage for copies, and `pg_dump` on the worker (go-live G-32).
