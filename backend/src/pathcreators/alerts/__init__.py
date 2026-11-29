"""Problems reach the event's managers before teams notice (E12.S3, OPS-04, NFR-04).

* ``rules.py``: when each alert holds (team setup and repository failures and quota 80/100 %
  reuse the console overview's rules; upstream near limit or unhealthy; gateway error spikes;
  builder-token misuse: many networks, bursts).
* ``evaluate.py``: the worker's ``alerts.evaluate`` job (``jobs.py``) fires an alert once per
  threshold crossing, re-arms it on recovery, rate-limits sending and audits everything.
* ``subscribers.py`` + ``delivery.py``: ``alert.fired`` goes out by email to the event's
  managers and to the event's optional chat webhook (``channel.py``, sealed in the credential
  store).
* ``sightings.py``: the gateway records which (hashed) networks each builder token is used
  from; ``gateway_middleware.py`` registers it with the gateway.
* ``router.py`` (``/api/alerts``), ``service.py``: the console panel's data and actions.

See ``README.md``, including how these relate to the Prometheus/Alertmanager rules.
"""
