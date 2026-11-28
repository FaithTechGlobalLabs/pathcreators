# ADR-012: Gateway API with Envoy Gateway instead of ingress-nginx

- **Status:** Accepted (orchestrator decision under ADR-011, 2026-11-29)
- **Date:** 2026-11-29
- **Deciders:** Orchestrator (ADR-011 autonomy); implemented in E01.S2
- **Story / task:** E01.S2.T4, E01.S2.T5; affects E07 (team apps)
- **Requirements:** NFR-01, NFR-03, NFR-05, NFR-12

## Context and problem

Implementation-plan §3.2 chose **ingress-nginx** for cluster ingress. The Kubernetes project retired ingress-nginx in March 2026, and it has had no security patches since. Every request to PathCreators passes through this component, including the AI gateway's long streaming responses, and so will every team app from E07. We should not launch on an unmaintained edge proxy.

The same layer has to serve both k3d (local staging) and DigitalOcean (staging, production). On k3d it uses a local-CA certificate. On DigitalOcean it uses Let's Encrypt DNS-01, sits behind a DO load balancer and receives the client address via the PROXY protocol.

## Decision drivers

- Maintained, with regular security releases.
- A standard API, so routes are portable and a later controller swap does not touch app charts.
- Safe multi-tenancy: team namespaces (E07) must be able to publish their own routes without being able to claim a platform hostname.
- The same version and configuration on k3d and DigitalOcean.
- Works with cert-manager, the PROXY protocol, long SSE responses and a 32 MB request body limit.

## Considered options

1. **Keep ingress-nginx**: no work now. Rejected: unpatched since 2026-03.
2. **Gateway API + Envoy Gateway**: the CNCF Envoy project's own Gateway API controller. It supports the PROXY protocol, client-IP detection and request buffering with a size limit through its own policy CRDs (`ClientTrafficPolicy`, `BackendTrafficPolicy`).
3. **Gateway API + Traefik**: mature, and k3s ships it. Its Gateway API support lags behind its own CRDs, and features such as the PROXY protocol trust list are set per entrypoint in static config, not per Gateway.
4. **Gateway API + NGINX Gateway Fabric**: F5's successor to ingress-nginx. It is younger, and its policy surface for client IP and per-route body limits is still growing.

## Decision

**Option 2.** Envoy Gateway **v1.9.4** (Helm chart `oci://docker.io/envoyproxy/gateway-helm`, pinned in `infra/terraform/modules/cluster-addons`) is installed by the same Terraform module on k3d and DigitalOcean. It brings the standard-channel Gateway API CRDs.

- **One shared Gateway** `pathcreators-gateway/pathcreators` with these listeners:
  - `http`: redirects to HTTPS;
  - `https-apex` (`<zone>`) and `https-services` (`*.<zone>`): accept routes only from `pathcreators-system`;
  - `https-apps` (`*.apps.<zone>`): accepts routes only from namespaces labelled `pathcreators.io/team-routes=allowed`. **E07 team apps publish HTTPRoutes in their own namespaces** against this listener.
- **TLS stays with cert-manager.** The listeners use wildcard certificates in the Gateway's namespace. On k3d they come from the local CA ClusterIssuer; at go-live they come from Let's Encrypt DNS-01 through DigitalOcean DNS.
- **The platform chart routes with HTTPRoutes:**
  - the web app and API are on the apex;
  - the AI gateway is on `gateway.<zone>`, with a 900 s request timeout for streaming;
  - a `BackendTrafficPolicy` caps AI gateway request bodies at **32 MiB**. Larger requests get 413. Responses are not buffered.
- **Client address:**
  - On DigitalOcean the LB sends the PROXY protocol, and the `ClientTrafficPolicy` requires it.
  - Envoy trusts no client-sent `X-Forwarded-For` hops and appends the real address.
  - A NetworkPolicy admits only the VPC range (the LB) to the Envoy pods. This also closes the node ports DOKS leaves open to the internet.
  - uvicorn trusts forwarded headers only from the pod network (`FORWARDED_ALLOW_IPS`), and a NetworkPolicy ensures only the Envoy pods can connect to the app.

## Consequences

- Positive: a maintained edge, a standard routing API, safe per-namespace routing for team apps, and the same configuration on k3d and DigitalOcean.
- Negative: more moving parts than a single controller (GatewayClass, EnvoyProxy, Gateway, policies). Envoy Gateway's policy CRDs are `v1alpha1` and may change between minor versions, so read the release notes when upgrading.
- The DigitalOcean load balancer's IP is read from the DigitalOcean API, not from the Service status, because the PROXY-protocol hostname annotation replaces the IP in the status. The first `20-cluster` apply waits for the LB.
- implementation-plan §3.2 still says ingress-nginx. The orchestrator should update the plan (agents don't edit `docs/plan/`).
- Upgrades: bump `envoy_gateway_chart_version` and re-apply. The chart upgrades the Gateway API CRDs with it.
