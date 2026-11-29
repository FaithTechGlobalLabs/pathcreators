"""No team exceeds its budget (E13.S3: COST-01, COST-02, COST-03, M-7).

* ``model.py``: the per-team cost model (pure): fixed costs over a lifetime, the AI budget, the
  cap check. ``settings.py``: lead time, set-up minutes, minimum AI budget, retention.
* ``costs.py``: the model applied to events, with prices from ``spend_prices`` and quantities
  from what the orchestrator provisions. ``max_ai_budget_micros`` / ``apply_ai_budgets`` are
  what ``gateway/quota`` calls (provisioning, the CLI's check, the gateway's clamp).
* ``service.py``: price changes and the console's spend breakdown. API: ``api/spend.py``.

**Why fixed costs are a ceiling (COST-02).** A team can't provision anything billable beyond
what PathCreators gives it, so what is provisioned is the most it can cost besides AI:

* Kubernetes: the namespace ResourceQuota bounds requested CPU and memory (what the hosting
  estimate counts), pods, Deployments and Services, and allows **no** LoadBalancers, NodePorts
  or PersistentVolumeClaims (each billed outside the node pool). The LimitRange gives every
  container a request, so no pod slips past the quota. The deploy identity may only change
  Deployments, Services and ConfigMaps in its own namespace: no volumes, Jobs, StatefulSets,
  DaemonSets, Ingresses, routes, namespaces or quotas (ADR-005, ``team_namespace.py``).
* Database: one database per team on the shared server, owned by the platform; at its size
  limit it turns read-only and at 120 % the role is locked out (``teams_database/admin.py``).
* CI: builds run on the org's GitHub Actions minutes under an org spending limit (ADR-004);
  teams can't buy minutes.
* AI: the gateway clamps each team's budget to the cap minus its fixed costs
  (``max_ai_budget_micros``), whatever its quota says, and the quota CLI refuses a manual
  budget above it. Design searches are counted at their quota (0 until E10 prices them).

``tests/unit/test_spend_model.py`` pins each of these on the objects actually provisioned.
"""
