"""Admin screens for the AI gateway's upstreams (E12.S4, GW-12 … GW-15, NFR-01, NFR-07).

The upstream pool, routing policies and credentials already have their admin APIs
(``/api/admin/routing``, ``/api/admin/credentials``). This feature adds what the admin screens
need on top: the price table (``/api/admin/ai-gateway/prices``), capacity from the upstreams'
declared limits (``/capacity``) and the audit trail of every change to any of them
(``/changes``). Admins only; every change is audited where it is made.
"""
