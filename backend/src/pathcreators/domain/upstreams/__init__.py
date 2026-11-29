"""AI gateway upstreams as data (zone gateway-providers, GW-12, ADR-008, ADR-010).

Three types only: ``anthropic_api``, ``cloud_claude``, ``other_provider``. There is no
``subscription`` type (ADR-010): it is refused by ``parse_upstream_type``, the table's check
constraint and the gateway's adapter registry.
"""

from pathcreators.domain.upstreams.service import (
    DbUpstreamSource,
    StaticUpstreamSource,
    UpstreamSource,
    list_upstreams,
    register_upstream,
    set_upstream_enabled,
)
from pathcreators.domain.upstreams.spec import (
    UPSTREAM_TYPES,
    Capabilities,
    UnsupportedUpstreamTypeError,
    UpstreamSpec,
    UpstreamType,
    parse_upstream_type,
)

__all__ = [
    "UPSTREAM_TYPES",
    "Capabilities",
    "DbUpstreamSource",
    "StaticUpstreamSource",
    "UnsupportedUpstreamTypeError",
    "UpstreamSource",
    "UpstreamSpec",
    "UpstreamType",
    "list_upstreams",
    "parse_upstream_type",
    "register_upstream",
    "set_upstream_enabled",
]
