# Architecture decision records

An ADR is a short record of one significant decision: the problem, the options we weighed, what we chose and what it costs us. ADRs let someone joining later (a person or an agent) see why the code looks the way it does, without asking.

## When to write one

- You want to revisit a choice in [implementation-plan §3.2](../plan/implementation-plan.md#32-decided-in-this-plan).
- You make a vendor, hosting or architecture decision that someone could reasonably question later.
- A spike concludes. The E02 spikes produce ADR-001 to ADR-009 (see [E02](../plan/epics/E02-proven-foundations.md)).
- A vendor answers a question that changes what we build. Record the answer here, not only in chat or email.

If you are unsure, write one. A short ADR costs little.

## Numbering and file names

- Files are named `NNNN-kebab-title.md`, for example `0002-gateway-approach.md`.
- Numbers are four digits, sequential, and never reused. Take the next free number when you open the pull request. If someone merges the same number first, renumber yours on rebase.
- The plan refers to ADRs as `ADR-001`. That is the same record as file `0001-…`. In text, write `ADR-0001` or `ADR-001`; both are fine.
- `0000-template.md` is the template, not a decision.

## Statuses

| Status | Meaning |
| --- | --- |
| Proposed | Written and open for review. Not yet binding. |
| Accepted | A human has agreed. The code should follow it. |
| Superseded by ADR-NNNN | A later ADR replaced it. Kept for history. |

**Never delete or rewrite an accepted ADR.** To change a decision, write a new ADR that explains what changed, then edit only the old ADR's status line to `Superseded by ADR-NNNN`. Fixing a typo or a broken link is fine.

## How to add one

1. Copy [`0000-template.md`](./0000-template.md) to `NNNN-kebab-title.md`.
2. Fill it in. Keep it to a page or two. Link to spike code, vendor answers and requirement IDs rather than pasting them.
3. Set the status to **Proposed** and add a row to the index below.
4. Open a pull request (or include it in your story's pull request). A human review moves it to **Accepted**.
5. If it supersedes an earlier ADR, update that ADR's status line and its row in the index in the same pull request.

## Index

| ADR | Title | Status |
| --- | --- | --- |
| [0000](./0000-template.md) | Template | n/a |
