"""Claude through a cloud provider (``cloud_claude``: Amazon Bedrock, Google Vertex AI; C-12).

Both clouds take the Anthropic Messages body with the model moved out of it, and answer in
Anthropic's format (Vertex: the same SSE; Bedrock: Anthropic events inside AWS event-stream
frames, converted back to SSE here). ``settings.provider`` picks the cloud:

=========  ===================================================================================
bedrock    ``settings.region`` (signing region). ``base_url``
           ``https://bedrock-runtime.<region>.amazonaws.com``. Credential (one org
           credential, kind ``cloud_credential``): JSON ``{"access_key_id", "secret_access_key",
           "session_token"?}`` signed with SigV4 (botocore), or ``{"api_key"}`` for a Bedrock
           API key (bearer). ``model_map`` maps Claude Code's model ids to Bedrock model or
           inference-profile ids (``us.anthropic.claude-sonnet-4-5-20250929-v1:0``).
vertex     ``settings.project`` and ``settings.region`` (``global`` or e.g. ``us-east5``).
           ``base_url`` ``https://<region>-aiplatform.googleapis.com`` (or
           ``https://aiplatform.googleapis.com`` for ``global``). Credential: a service-account
           JSON key (google-auth mints and refreshes the access token). ``model_map`` maps to
           Vertex ids (``claude-sonnet-4-5@20250929``).
=========  ===================================================================================

Errors come back with an HTTP status the pool understands (429 and 5xx fail over, 401/403
mark the credential bad, 404 means "model not served here") and an Anthropic error body.

Built against the documented wire formats and verified against local fakes
(``tests/gateway/fakes/{bedrock,vertex}_upstream.py``). Details marked **confirm at go-live**
could not be checked without a real account.
"""

from __future__ import annotations

from collections.abc import Mapping

from pathcreators.domain.upstreams.spec import UpstreamSpec
from pathcreators.gateway.providers.base import (
    AdapterContext,
    AdapterUnavailableError,
    ProviderAdapter,
    UpstreamRequest,
    UpstreamResponse,
)

CLOUD_DROPPED_FIELDS = frozenset({"model"})


CLOUD_SAFE_BETAS: frozenset[str] = frozenset(
    {
        "interleaved-thinking-2025-05-14",
        "fine-grained-tool-streaming-2025-05-14",
        "token-efficient-tools-2025-02-19",
        "output-128k-2025-02-19",
        "context-1m-2025-08-07",
        "context-management-2025-06-27",
    }
)
"""The betas forwarded to a cloud by default: ones Anthropic documents for Claude on Bedrock
and Vertex. Everything else Claude Code sends (``claude-code-20250219``, newer betas) is
dropped, because a beta a cloud doesn't know can fail the whole request. **Confirm at
go-live** against each cloud's current list for the chosen models."""


def betas_for(spec: UpstreamSpec, headers: Mapping[str, str]) -> list[str]:
    """The ``anthropic-beta`` values to send to a cloud. ``settings.forward_betas``: ``safe``
    (default: ``CLOUD_SAFE_BETAS``), ``all``, ``none``, or a comma-separated allowlist."""
    sent = [b.strip() for b in headers.get("anthropic-beta", "").split(",") if b.strip()]
    mode = str(spec.settings.get("forward_betas", "safe")).strip()
    if mode == "safe":
        return [b for b in sent if b in CLOUD_SAFE_BETAS]
    if mode == "all":
        return sent
    if mode == "none":
        return []
    allowed = {b.strip() for b in mode.split(",")}
    return [b for b in sent if b in allowed]


class _Unconfigured:
    def __init__(self, spec: UpstreamSpec, reason: str) -> None:
        self.spec = spec
        self._reason = reason

    async def send(self, request: UpstreamRequest) -> UpstreamResponse:
        raise AdapterUnavailableError(f"upstream {self.spec.name}: {self._reason}")


def cloud_adapter(spec: UpstreamSpec, ctx: AdapterContext) -> ProviderAdapter:
    from pathcreators.gateway.providers.bedrock import BedrockAdapter
    from pathcreators.gateway.providers.vertex import VertexAdapter

    if spec.provider == "bedrock":
        return BedrockAdapter(spec, ctx)
    if spec.provider == "vertex":
        return VertexAdapter(spec, ctx)
    return _Unconfigured(spec, "cloud Claude needs settings.provider = bedrock or vertex")
