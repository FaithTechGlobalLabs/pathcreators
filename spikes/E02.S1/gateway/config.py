"""Gateway spike configuration: upstreams and routing policy are data (GW-12, GW-13)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

SPIKE_DIR = Path(__file__).resolve().parent.parent
REPO_SECRETS = SPIKE_DIR.parent.parent / ".secrets"


def _expand(value: Any) -> Any:
    if isinstance(value, str):
        return re.sub(r"\$\{(\w+)(?::-([^}]*))?\}", lambda m: os.environ.get(m.group(1), m.group(2) or ""), value)
    if isinstance(value, list):
        return [_expand(v) for v in value]
    if isinstance(value, dict):
        return {k: _expand(v) for k, v in value.items()}
    return value


@dataclass
class Capabilities:
    tool_use: bool = True
    streaming: bool = True
    context: int = 200_000
    max_output_tokens: int | None = None  # provider's output limit; translated requests are clamped to it


@dataclass
class UpstreamConfig:
    id: str
    type: str  # anthropic | openai_translate | vertex | bedrock
    base_url: str = ""
    credential_ref: str | None = None  # file name inside secrets_dir; never the value
    enabled: bool = True
    model_map: dict[str, str] = field(default_factory=dict)  # requested -> served; "*" = default
    capabilities: Capabilities = field(default_factory=Capabilities)
    extra: dict[str, Any] = field(default_factory=dict)  # adapter specific (region, project...)

    def served_model(self, requested: str) -> str:
        return self.model_map.get(requested) or self.model_map.get("*") or requested


@dataclass
class Policy:
    tiers: list[list[str]]
    allowed_models: list[str] = field(default_factory=lambda: ["*"])
    default_model: str | None = None
    cooldown_seconds: float = 30.0


@dataclass
class GatewayConfig:
    secrets_dir: Path
    state_file: Path
    usage_log: Path | None
    upstreams: list[UpstreamConfig]
    policy: Policy
    # Per-denial HTTP status override, e.g. {"event_closed": 403}. Default: 401 for token
    # problems, 429 + x-should-retry:false for policy denials (ADR-002 records why).
    denial_status: dict[str, int] = field(default_factory=dict)

    def read_secret(self, name: str) -> str:
        """Read one secret file by name. Fails clearly; never logs the value."""
        path = self.secrets_dir / name
        if not path.is_file():
            raise MissingSecret(f"secret '{name}' not found: expected a file at {path} (see implementation-plan §6)")
        value = path.read_text().strip()
        if not value:
            raise MissingSecret(f"secret file {path} is empty")
        return value


class MissingSecret(RuntimeError):
    pass


def load_config(path: str | Path) -> GatewayConfig:
    raw = _expand(yaml.safe_load(Path(path).read_text()))
    ups = []
    for u in raw["upstreams"]:
        caps = Capabilities(**u.pop("capabilities", {}))
        known = {k: u.pop(k) for k in list(u) if k in UpstreamConfig.__dataclass_fields__}
        ups.append(UpstreamConfig(capabilities=caps, extra=u, **known))
    pol = Policy(**raw["policy"])
    return GatewayConfig(
        secrets_dir=Path(raw.get("secrets_dir") or REPO_SECRETS),
        state_file=Path(raw["state_file"]),
        usage_log=Path(raw["usage_log"]) if raw.get("usage_log") else None,
        upstreams=ups,
        policy=pol,
        denial_status={k: int(v) for k, v in (raw.get("denial_status") or {}).items()},
    )
