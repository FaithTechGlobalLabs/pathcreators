"""The ``web_address`` part (HOST-02, E07.S4) against the in-memory Kubernetes API, with the
Gateway's verdicts played by the test."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from pathcreators.deployments.settings import DeploymentSettings
from pathcreators.integrations.kubernetes.api import Manifest, ObjectRef
from pathcreators.integrations.kubernetes.fake import FakeKubernetesApi
from pathcreators.integrations.kubernetes.team_namespace import TeamNamespaceSettings
from pathcreators.orchestrator.framework import EnvironmentSpec, ReconcileContext, ReconcileError
from pathcreators.orchestrator.reconcilers.web_address import (
    WebAddressReconciler,
    candidates,
    listener_verdict,
    route_verdict,
)

TEAM = uuid.UUID("00000000-0000-4000-8000-0000000000aa")
EVENT = uuid.UUID("00000000-0000-4000-8000-0000000000ee")
NS = f"team-bn1-lumen-{TEAM.hex}"
GW = "pathcreators-gateway"
LISTENER = f"apps-{EVENT.hex}"
APPS = "apps.example.org"


def cond(kind: str, status: str, reason: str = "", generation: int = 1) -> dict[str, Any]:
    return {"type": kind, "status": status, "reason": reason, "observedGeneration": generation}


READY_LISTENER = {
    "conditions": [cond("Accepted", "True")],
    "listeners": [
        {
            "name": "https",
            "conditions": [
                cond("Accepted", "True"),
                cond("ResolvedRefs", "True"),
                cond("Programmed", "True"),
            ],
        }
    ],
}


class Gateway(FakeKubernetesApi):
    """Stamps the status a Gateway controller would write onto what is read back."""

    listener_status: dict[str, Any] | None = None
    route_accepted: str | None = "True"

    async def get(self, ref: ObjectRef) -> Manifest | None:
        found = await super().get(ref)
        if found is None:
            return None
        found["metadata"]["generation"] = 1
        if ref.kind == "ListenerSet" and self.listener_status is not None:
            found["status"] = self.listener_status
        if ref.kind == "HTTPRoute" and self.route_accepted is not None:
            found["status"] = {
                "parents": [
                    {
                        "parentRef": {"name": LISTENER, "namespace": GW},
                        "conditions": [cond("Accepted", self.route_accepted, "NotAllowed")],
                    }
                ]
            }
        return found


class Book:
    """The address book in memory: one event, its environments' claims."""

    def __init__(self, taken: dict[str, uuid.UUID] | None = None) -> None:
        self.hosts: dict[uuid.UUID, str] = {}
        self.taken = dict(taken or {})
        self.urls: dict[uuid.UUID, str | None] = {}

    async def event_slug(self, event_id: uuid.UUID) -> str:
        return "bn1"

    async def claim(self, environment_id: uuid.UUID, event_id: uuid.UUID, hosts: list[str]) -> str:
        if self.hosts.get(environment_id) in hosts:
            return self.hosts[environment_id]
        for host in hosts:
            if self.taken.get(host, environment_id) == environment_id:
                self.taken[host] = environment_id
                self.hosts[environment_id] = host
                return host
        raise AssertionError("no free host")

    async def set_url(self, environment_id: uuid.UUID, url: str | None) -> None:
        self.urls[environment_id] = url

    async def release(self, environment_id: uuid.UUID) -> None:
        host = self.hosts.pop(environment_id, None)
        self.taken.pop(host or "", None)
        self.urls[environment_id] = None


ENV = uuid.uuid4()


def ctx() -> ReconcileContext:
    spec = EnvironmentSpec(
        environment_id=ENV,
        team_id=TEAM,
        event_id=EVENT,
        team_name="Lumen",
        event_name="Build Night 1",
        namespace=NS,
        database_name="t_db",
    )
    return ReconcileContext(spec=spec, attempt=1)


class Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.now += seconds


def reconciler(api: Gateway, book: Book, port: int | None = None) -> WebAddressReconciler:
    clock = Clock()
    return WebAddressReconciler(
        api,
        DeploymentSettings(
            deployments_cluster_issuer="pathcreators-local-ca",
            deployments_apps_public_port=port,
            deployments_listener_wait_seconds=5,
        ),
        TeamNamespaceSettings(team_namespace_apps_domain=APPS),
        book=book,
        sleep=clock.sleep,
        clock=clock,
    )


def cluster(listener_status: dict[str, Any] | None = READY_LISTENER) -> Gateway:
    api = Gateway()
    api.listener_status = listener_status
    for ns in (NS, GW):
        api.objects[("v1", "Namespace", None, ns)] = {"metadata": {"name": ns}}
    return api


async def test_the_team_gets_its_address_once_the_gateway_serves_it() -> None:
    api, book = cluster(), Book()
    result = await reconciler(api, book, port=59023).reconcile(ctx())
    assert result.details == {
        "host": f"lumen.bn1.{APPS}",
        "url": f"https://lumen.bn1.{APPS}:59023",
        "listener": f"{GW}/{LISTENER}",
    }
    assert book.urls[ENV] == f"https://lumen.bn1.{APPS}:59023"
    cert = api.find("Certificate", LISTENER, GW)
    assert cert["spec"]["dnsNames"] == [f"*.bn1.{APPS}"]  # the event's slug, not its name
    assert cert["spec"]["issuerRef"]["name"] == "pathcreators-local-ca"
    assert (
        api.find("ListenerSet", LISTENER, GW)["metadata"]["labels"]["pathcreators.io/event-slug"]
        == "bn1"
    )
    route = api.find("HTTPRoute", "web", NS)
    assert route["spec"]["hostnames"] == [f"lumen.bn1.{APPS}"]
    assert route["spec"]["parentRefs"][0]["name"] == LISTENER
    assert api.kinds_in(NS) == {"HTTPRoute": ["web"]}


async def test_a_name_another_team_has_gets_the_next_number() -> None:
    api = cluster()
    book = Book(taken={f"lumen.bn1.{APPS}": uuid.uuid4(), f"lumen-2.bn1.{APPS}": uuid.uuid4()})
    result = await reconciler(api, book).reconcile(ctx())
    assert result.details["host"] == f"lumen-3.bn1.{APPS}"
    assert api.find("HTTPRoute", "web", NS)["spec"]["hostnames"] == [f"lumen-3.bn1.{APPS}"]
    # A retry keeps the claim.
    await reconciler(api, book).reconcile(ctx())
    assert book.hosts[ENV] == f"lumen-3.bn1.{APPS}"
    assert candidates("Ünïcode Team!", "bn1", APPS)[:2] == [
        f"unicode-team.bn1.{APPS}",
        f"unicode-team-2.bn1.{APPS}",
    ]
    assert candidates("🚀", "bn1", APPS)[0] == f"team.bn1.{APPS}"


@pytest.mark.parametrize(
    "status",
    [
        None,  # not reported yet
        {"conditions": [cond("Accepted", "True")]},  # listeners not reported yet
        {
            "conditions": [cond("Accepted", "True")],
            "listeners": [
                {
                    "name": "https",
                    "conditions": [
                        cond("Accepted", "True"),
                        cond("ResolvedRefs", "False", "InvalidCertificateRef"),
                        cond("Programmed", "False", "Invalid"),
                    ],
                }
            ],
        },  # the certificate is still being issued
        {
            "conditions": [cond("Accepted", "False", "NotAllowed", generation=0)],
        },  # an older version's verdict
    ],
)
async def test_not_served_yet_records_nothing_and_retries(status: dict[str, Any] | None) -> None:
    api, book = cluster(listener_status=status), Book()
    with pytest.raises(ReconcileError) as err:
        await reconciler(api, book).reconcile(ctx())
    assert err.value.retryable is True
    assert "isn't served yet" in err.value.message
    assert ENV not in book.urls  # no URL until the Gateway serves it


@pytest.mark.parametrize(
    ("status", "words"),
    [
        ({"conditions": [cond("Accepted", "False", "NotAllowed")]}, "allowedListeners"),
        (
            {
                "conditions": [cond("Accepted", "True")],
                "listeners": [
                    {
                        "name": "https",
                        "conditions": [cond("Conflicted", "True", "HostnameConflict")],
                    }
                ],
            },
            "already serves this event's hostnames",
        ),
    ],
)
async def test_a_refusal_stops_with_the_fix(status: dict[str, Any], words: str) -> None:
    api, book = cluster(listener_status=status), Book()
    with pytest.raises(ReconcileError) as err:
        await reconciler(api, book).reconcile(ctx())
    assert err.value.retryable is False
    assert words in err.value.message
    assert ENV not in book.urls


async def test_a_refused_route_stops_too() -> None:
    api, book = cluster(), Book()
    api.route_accepted = "False"
    with pytest.raises(ReconcileError) as err:
        await reconciler(api, book).reconcile(ctx())
    assert err.value.retryable is False
    assert "route NotAllowed" in err.value.message


async def test_teardown_removes_the_route_and_gives_the_name_back() -> None:
    api, book = cluster(), Book()
    r = reconciler(api, book)
    await r.reconcile(ctx())
    await r.teardown(ctx())
    assert api.find("HTTPRoute", "web", NS) is None
    assert api.find("ListenerSet", LISTENER, GW) is not None  # other teams use it
    assert ENV not in book.hosts
    assert book.urls[ENV] is None
    await r.teardown(ctx())  # already gone is fine


def test_verdicts_read_listener_level_conditions() -> None:
    assert listener_verdict({"metadata": {"generation": 1}, "status": READY_LISTENER}).state == (
        "ready"
    )
    assert listener_verdict(None).state == "pending"
    assert route_verdict(None, LISTENER, GW).state == "pending"
    other_parent = {
        "metadata": {"generation": 1},
        "status": {"parents": [{"parentRef": {"name": "elsewhere", "namespace": GW}}]},
    }
    assert route_verdict(other_parent, LISTENER, GW).state == "pending"


async def test_cluster_errors_are_reported_in_words() -> None:
    api, book = cluster(), Book()
    api.fail("apply", kind="HTTPRoute", status=403, reason="Forbidden")
    with pytest.raises(ReconcileError) as err:
        await reconciler(api, book).reconcile(ctx())
    assert "refused to create the team's route" in err.value.message
    assert err.value.retryable is False
    api.heal()
    api.fail("apply", kind="ListenerSet", status=503)
    with pytest.raises(ReconcileError) as err:
        await reconciler(api, book).reconcile(ctx())
    assert err.value.retryable is True
