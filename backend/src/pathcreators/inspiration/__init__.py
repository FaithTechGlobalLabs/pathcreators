"""Design inspiration on the team page (E10.S3, DES-06, D-02): participants search Mobbin from
the web app, with no terminal and no Mobbin login.

It is a second door into the **same** design gateway (``design_gateway/``), not a second
gateway: the same ``DesignGateway`` service, so the same design quota, team and workspace
rates, Mobbin pause, metering into ``design_usage`` and licence rules (no caching, nothing
stored, image URLs logged by host only). Searches from Claude Code and from the team page
count against one quota.

* ``settings.py``: the licence switch (``inspiration_web_search``). Off by default in staging
  and production until Mobbin confirms that people without a seat may see results (D-02,
  ADR-003 option B); on locally and in tests.
* ``access.py``: the access pipeline for a signed-in team member (web session instead of a
  builder token), built from the AI and design gateways' own steps.
* ``service.py``: builds the gateway in the API process and turns its answers and refusals
  into what the team page shows.

The router is ``api/inspiration.py``; the section is
``frontend/src/features/team-page/sections/inspiration.tsx``.
"""
