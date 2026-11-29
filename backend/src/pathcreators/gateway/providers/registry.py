"""Adapter registry: one factory per upstream type.

``anthropic_api`` is built (``AnthropicApiAdapter``). ``cloud_claude`` and ``other_provider``
are valid upstream types whose adapters arrive with E06.S7: until then they register as
``UnbuiltAdapter``, which the pool skips with a clear reason instead of failing at start-up.
E06.S7 replaces them with ``register_adapter(UpstreamType.CLOUD_CLAUDE, VertexAdapter)`` etc.

There is no ``subscription`` type to register (ADR-010): ``register_adapter`` only accepts an
``UpstreamType``, and ``build_adapter`` refuses anything else.
"""

from __future__ import annotations

from pathcreators.domain.upstreams.spec import UpstreamSpec, UpstreamType, parse_upstream_type
from pathcreators.gateway.providers.anthropic import AnthropicApiAdapter
from pathcreators.gateway.providers.base import (
    AdapterContext,
    AdapterFactory,
    AdapterUnavailableError,
    ProviderAdapter,
    UpstreamRequest,
    UpstreamResponse,
)


class UnbuiltAdapter:
    """A valid upstream type whose adapter is not written yet. Always unavailable."""

    def __init__(self, spec: UpstreamSpec, ctx: AdapterContext) -> None:
        self.spec = spec

    async def send(self, request: UpstreamRequest) -> UpstreamResponse:
        raise AdapterUnavailableError(
            f"upstream {self.spec.name}: the {self.spec.type.value} adapter is not built yet "
            "(E06.S7)"
        )


_FACTORIES: dict[UpstreamType, AdapterFactory] = {
    UpstreamType.ANTHROPIC_API: AnthropicApiAdapter,
    UpstreamType.CLOUD_CLAUDE: UnbuiltAdapter,
    UpstreamType.OTHER_PROVIDER: UnbuiltAdapter,
}


def register_adapter(upstream_type: UpstreamType, factory: AdapterFactory) -> None:
    if not isinstance(upstream_type, UpstreamType):
        raise TypeError("adapters register for an UpstreamType")
    _FACTORIES[upstream_type] = factory


def build_adapter(spec: UpstreamSpec, ctx: AdapterContext) -> ProviderAdapter:
    upstream_type = parse_upstream_type(str(spec.type))  # refuses subscription and unknowns
    return _FACTORIES[upstream_type](spec, ctx)
