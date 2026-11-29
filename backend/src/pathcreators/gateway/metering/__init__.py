"""Usage records and their cost (zone gateway-metering, GW-05, GW-10, D-06).

``sink.py`` is the gateway's usage sink (price, settle the team quota, buffer, log);
``writer.py`` writes buffered records to ``ai_usage_records`` and the team totals in batches;
``models.py`` is the table. No content is ever stored: metadata and token counts only.
"""
