"""Posting to a chat webhook without letting it reach inside our network (E12.S3, SSRF).

A webhook address is typed by an event manager, and the worker posts to it from inside the
cluster. So every post, and every save, checks where the address really goes:

* ``https`` only (``http`` only locally and in tests), no user name or password;
* a host given as a numeric address must be a plain, canonical IP: integer (``2130706433``),
  hex (``0x7f000001``) or short (``127.1``) forms are refused;
* the host is resolved, and **every** address it resolves to must be public
  (``ipaddress.is_global``): private, loopback, link-local (cloud metadata at
  169.254.169.254 included), CGNAT (100.64.0.0/10), multicast, reserved and unspecified
  addresses are refused. Locally and in tests, loopback (and only loopback) is also allowed,
  for the fake receiver;
* the post then **connects to the address that was checked**, not to a second lookup (no DNS
  rebinding), keeping the real host name in the ``Host`` header and in TLS (SNI and the
  certificate check use it). Redirects are not followed and proxies from the environment are
  not used (they would connect elsewhere).

Errors say what is wrong in plain words and never repeat the address (it is a secret).
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import socket
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import SplitResult, urlsplit, urlunsplit

import httpx2 as httpx

from pathcreators.settings import Environment

IPAddress = ipaddress.IPv4Address | ipaddress.IPv6Address
Resolver = Callable[[str, int], Awaitable[list[str]]]
DEV_ENVIRONMENTS = (Environment.LOCAL, Environment.TEST)
URL_MAX_LENGTH = 2000
_NUMERIC_HOST = re.compile(r"^[0-9a-fA-FxX.]+$")


class WebhookBlockedError(ValueError):
    """The address can't be used. The message is plain words, never the address."""


class WebhookError(RuntimeError):
    """The chat webhook refused, couldn't be reached, or was blocked. Never carries the URL."""


@dataclass(frozen=True)
class WebhookPolicy:
    allow_http: bool = False
    allow_loopback: bool = False

    @classmethod
    def for_environment(cls, environment: Environment) -> WebhookPolicy:
        dev = environment in DEV_ENVIRONMENTS
        return cls(allow_http=dev, allow_loopback=dev)


@dataclass(frozen=True)
class Target:
    """Where a checked webhook address goes."""

    parts: SplitResult
    host: str
    port: int
    address: IPAddress


async def system_resolver(host: str, port: int) -> list[str]:
    infos = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
    )
    return sorted({str(info[4][0]) for info in infos})


def literal_address(host: str) -> IPAddress | None:
    """The host as an IP address if it is one; raises for non-canonical numeric forms."""
    bare = host.strip("[]")
    try:
        return ipaddress.ip_address(bare)
    except ValueError:
        pass
    if _NUMERIC_HOST.match(bare):
        digits_only = bare.replace(".", "").isdigit()
        try:
            socket.inet_aton(bare)
            parsable = True
        except OSError:
            parsable = False
        if digits_only or parsable or "0x" in bare.lower():
            raise WebhookBlockedError(
                "Use the webhook's normal address (a name like hooks.slack.com), not a number."
            )
    return None


def check_address(address: IPAddress, policy: WebhookPolicy) -> None:
    ip = address
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if policy.allow_loopback and ip.is_loopback:
        return
    if not ip.is_global or ip.is_multicast:
        raise WebhookBlockedError(
            "That address points inside a private network. Use the public webhook address "
            "from your chat tool."
        )


async def resolve_checked(
    url: str, policy: WebhookPolicy, resolver: Resolver = system_resolver
) -> Target:
    """Check a webhook address end to end (module docstring) and return where to connect."""
    raw = url.strip()
    if not raw:
        raise WebhookBlockedError("Paste the webhook address your chat tool gave you.")
    if len(raw) > URL_MAX_LENGTH or any(c.isspace() or ord(c) < 32 for c in raw):
        raise WebhookBlockedError("That doesn't look like a webhook address. Paste it as one line.")
    parts = urlsplit(raw)
    allowed = ("https", "http") if policy.allow_http else ("https",)
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        raise WebhookBlockedError("That doesn't look like a webhook address.") from None
    if parts.scheme not in allowed or not parts.hostname:
        raise WebhookBlockedError(
            "Use the full webhook address, starting with https:// (for example a Slack "
            "incoming webhook)."
        )
    if parts.username or parts.password:
        raise WebhookBlockedError("The webhook address can't contain a user name or password.")
    host = parts.hostname
    literal = literal_address(host)
    if literal is not None:
        check_address(literal, policy)
        return Target(parts, host, port, literal)
    try:
        found = await resolver(host, port)
    except (OSError, UnicodeError):
        found = []
    if not found:
        raise WebhookBlockedError(
            "We couldn't find that webhook address. Check it, or copy it again from your chat tool."
        )
    addresses = [ipaddress.ip_address(a.split("%", 1)[0]) for a in found]
    for address in addresses:
        check_address(address, policy)  # every answer, so a rebinding name can't slip through
    return Target(parts, host, port, addresses[0])


class PinnedWebhookSender:
    """Posts JSON to a webhook after ``resolve_checked``, connecting to the checked address."""

    def __init__(
        self,
        policy: WebhookPolicy,
        *,
        timeout_seconds: float = 10.0,
        resolver: Resolver = system_resolver,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._policy = policy
        self._timeout = timeout_seconds
        self._resolver = resolver
        self._transport = transport

    async def post(self, url: str, payload: dict[str, Any]) -> None:
        try:
            target = await resolve_checked(url, self._policy, self._resolver)
        except WebhookBlockedError:
            raise WebhookError("blocked: not a public address") from None
        ip = str(target.address)
        netloc_ip = f"[{ip}]" if target.address.version == 6 else ip
        default_port = 443 if target.parts.scheme == "https" else 80
        if target.parts.port:
            netloc_ip += f":{target.port}"
        pinned = urlunsplit(
            (target.parts.scheme, netloc_ip, target.parts.path or "/", target.parts.query, "")
        )
        host_header = target.host if target.port == default_port else f"{target.host}:{target.port}"
        extensions = {"sni_hostname": target.host} if target.parts.scheme == "https" else {}
        try:
            async with httpx.AsyncClient(
                timeout=self._timeout,
                follow_redirects=False,
                trust_env=False,
                transport=self._transport,
            ) as client:
                response = await client.post(
                    pinned,
                    json=payload,
                    headers={"Host": host_header},
                    extensions=extensions,
                )
        except httpx.HTTPError as error:
            raise WebhookError(f"transport: {type(error).__name__}") from None
        if not 200 <= response.status_code < 300:
            raise WebhookError(f"http {response.status_code}")
