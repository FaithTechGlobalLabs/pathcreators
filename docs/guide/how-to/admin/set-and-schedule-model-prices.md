# How to set and schedule model prices

Add a model price so PathCreators counts AI spend correctly, now or from a later date (for example, when the provider's price changes on the 1st of the month). Team AI budgets and spend caps are counted with these prices.

**Who can do this:** [admins](../../glossary.md#admin).

## Before you start

- Have the provider's prices in US dollars **per million tokens**, for input and output (and cache write and read, if they differ from the usual 1.25 × and 0.1 × the input price).
- Have the model id, for example `claude-sonnet-4-5`, or a pattern such as `claude-sonnet-4-5*`.

## Add or schedule a price

A price is never edited: to change one, add a new price for the same model. The old one stays as history, and requests already charged keep their price.

1. In the sidebar, select **AI gateway**, then the **Prices** tab.
2. Select **Add price**.
3. Enter the **Model**. Leave **Upstream** as `*` for every upstream, or enter one upstream's name for a regional surcharge.
4. Enter the **Input price** and **Output price**. Leave **Cache write price** and **Cache read price** empty to use 1.25 × and 0.1 × the input price.
5. To schedule the price, pick a date and time in **Starts**. Leave it empty to start now.

   ![The Add a price panel with a model, input and output prices, and a start date in Starts highlighted.](../../images/admin/set-and-schedule-model-prices-1.png)

6. Select **Add price**, then select **Add price** again in the confirm box.

**Result:** for a price that starts now, PathCreators says "Saved the price for <model>. The gateway charges it within a minute." For a later one, it says when it starts, and the price is listed as **Scheduled**. On its start date it becomes **In effect** and the price it replaces becomes **Replaced**.

The row for `*` is charged for any model without its own price.

## Withdraw a scheduled price

You can withdraw a price that hasn't started yet, up to about 2 minutes before it starts.

1. On the **Prices** tab, find the **Scheduled** price.
2. Select **Withdraw**.

   ![A scheduled price for guide-demo-model starting 20 Dec 2026, with its Withdraw button highlighted.](../../images/admin/set-and-schedule-model-prices-2.png)

3. Select **Withdraw** in the confirm box.

   ![The Withdraw the price box: the current price stays, and the withdrawn one is never charged.](../../images/admin/set-and-schedule-model-prices-3.png)

**Result:** the current price stays. The withdrawn price is never charged. To see it, select **Show replaced and withdrawn prices (history)**.

## If something goes wrong

| You see | What it means | What to do |
| --- | --- | --- |
| "Enter the model id, for example claude-sonnet-4-5." | **Model** is empty. | Enter the model id. |
| "Use the model's id, for example claude-sonnet-4-5, or a pattern such as claude-sonnet-4-5* (* is the fallback for any model)." | The model id has characters that aren't allowed. | Copy the id from the provider's documentation. |
| "Enter a price in US dollars per million tokens." | A required price is empty. | Enter the price. |
| "That is more than $1000 per million tokens. Prices are per million tokens, not per token: check the number." | The number is far too high. | Enter the price per **million** tokens. |
| "A price can't start in the past: requests already charged keep their price. Choose now or a later date." | **Starts** is in the past. | Leave **Starts** empty, or pick a later time. |
| "Schedule prices at most two years ahead." | **Starts** is too far ahead. | Pick an earlier date. |
| "<model> already has a price starting at that moment. Pick another time." | Two prices for one model can't start at the same moment. | Pick another time, or withdraw the other price first. |
| "This price starts in less than 2 minute(s), and gateways may already have loaded it. Let it start, then add a newer price." | It's too late to withdraw. | Let it start, then add a newer price. |
| "This price has already applied, so it stays on record. Add a newer price instead." | The price is already in effect. | Add a newer price. |

## Related

- [How to confirm hosting and build prices](confirm-hosting-prices.md)
- [How to read the routing and capacity tabs](read-routing-and-capacity.md)
- [AI budget and access window](../../explanation/ai-budget-and-access-window.md)
