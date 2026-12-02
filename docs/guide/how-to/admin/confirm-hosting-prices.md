# How to confirm hosting and build prices

Replace PathCreators' estimated hosting, database and build prices with the real ones from your invoices. Until you do, organisers see an **Estimate** badge on spend: "Hosting, database and builds use estimated prices until a FaithTech admin confirms them."

**Who can do this:** whoever can run commands where the PathCreators API runs: the platform team, or an admin with access to the server.

## Before you start

- Have the real price from the invoice, in US dollars, in the unit the price uses (for example, per build minute).
- Locally, run the commands from the `backend` folder. On the server, run them through `kubectl`.

## Steps

1. List the prices and see which are still estimates.

   Locally:

   ```sh
   uv run python -m pathcreators.spend list
   ```

   On the server:

   ```sh
   kubectl -n pathcreators-system exec deploy/pathcreators-api -- python -m pathcreators.spend list
   ```

   ```text
   hosting_usd_per_vcpu_month            14.15  USD per reserved vCPU per month (estimate)
   database_usd_per_gib_month              2.4  USD per GiB of database size limit per month (estimate)
   ci_usd_per_minute                     0.008  USD per build minute (estimate)
   …
   ```

2. Set one price as confirmed, with a note saying where it comes from.

   ```sh
   uv run python -m pathcreators.spend set ci_usd_per_minute 0.008 --confirmed --note "GitHub invoice, Nov"
   ```

   On the server, add `-it` so it can ask you: `kubectl -n pathcreators-system exec -it deploy/pathcreators-api -- python -m pathcreators.spend set …`.

3. Read what would change. It lists the events that haven't opened yet whose team AI budgets follow, and warns if a spend cap would no longer cover a team's fixed costs:

   ```text
   No team budgets change: no event that hasn't opened yet is affected.
   Set ci_usd_per_minute to 0.008? [y/N]
   ```

4. Type `y` and press Enter to save, or press Enter to keep things as they are ("Nothing changed.").
5. Repeat for each price on the invoice.

**Result:** "Set ci_usd_per_minute to 0.008 (USD per build minute)." The price shows as `(confirmed)` in `list`. Events already open keep the prices they started with. The change is in [the audit log](../organiser/read-the-audit-log.md).

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "There is no price called '…'. Run `list` to see them." | The price's name is misspelt. | Copy the name from `list`. |
| "Warning: its spend cap no longer covers a team's fixed costs." | With the new price, a team's fixed costs are above that event's spend cap. | Ask the organiser to raise the event's spend cap before it opens. |
| "database_url is not set. …" | The command can't find the database settings. | Run it where the API runs. |

## Related

- [How to set and schedule model prices](set-and-schedule-model-prices.md) (AI prices are set on the AI gateway page)
- [AI budget and access window](../../explanation/ai-budget-and-access-window.md)
- [Tutorial: Set up PathCreators for your organisation's events](../../tutorials/admin.md)
