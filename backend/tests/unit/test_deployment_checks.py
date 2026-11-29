"""Unsafe deployments refuse to start: environment, proxies, SMTP, rate-limit store."""

from __future__ import annotations

from typing import Any

import pytest
from pydantic import SecretStr, ValidationError

from pathcreators.app import create_app
from pathcreators.integrations.email import (
    EmailConfigError,
    EmailDeliveryError,
    EmailMessage,
    EmailService,
    check_email_settings,
)
from pathcreators.integrations.email.settings import EmailSettings
from pathcreators.security.auth.ratelimit import RateLimitUnavailableError, RedisRateLimiter
from pathcreators.settings import (
    DeploymentConfigError,
    Environment,
    Settings,
    check_deployment,
    get_settings,
)

PRODUCTION_EMAIL: dict[str, Any] = {
    "smtp_host": "smtp.example.org",
    "email_from_address": "no-reply@pathcreators.example.org",
}


def test_kubernetes_needs_an_explicit_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PATHCREATORS_ENVIRONMENT")
    monkeypatch.setenv("KUBERNETES_SERVICE_HOST", "10.96.0.1")
    get_settings.cache_clear()
    with pytest.raises(DeploymentConfigError, match="PATHCREATORS_ENVIRONMENT"):
        create_app()
    # Explicitly local is a choice, not an accident:
    check_deployment(Settings(environment=Environment.LOCAL))


def test_without_kubernetes_local_stays_the_default(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("PATHCREATORS_ENVIRONMENT")
    monkeypatch.delenv("KUBERNETES_SERVICE_HOST", raising=False)
    check_deployment(Settings())


@pytest.mark.parametrize("environment", [Environment.STAGING, Environment.PRODUCTION])
def test_deployments_must_name_their_trusted_proxies(environment: Environment) -> None:
    with pytest.raises(DeploymentConfigError, match="trusted_proxy_cidrs"):
        check_deployment(Settings(environment=environment))
    check_deployment(Settings(environment=environment, trusted_proxy_cidrs="10.0.0.0/8"))


def test_the_helm_forwarded_allow_ips_is_used_as_a_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "10.42.0.0/16")
    assert Settings().trusted_proxies == ["10.42.0.0/16"]
    monkeypatch.setenv("PATHCREATORS_TRUSTED_PROXY_CIDRS", "10.0.0.0/8")
    assert Settings().trusted_proxies == ["10.0.0.0/8"]
    monkeypatch.delenv("PATHCREATORS_TRUSTED_PROXY_CIDRS")
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "*")  # trusting everyone is refused
    with pytest.raises(ValidationError):
        Settings()


def test_trusted_proxy_cidrs_are_validated() -> None:
    settings = Settings(trusted_proxy_cidrs="10.0.0.0/8, 192.168.1.10")
    assert settings.trusted_proxies == ["10.0.0.0/8", "192.168.1.10"]
    with pytest.raises(ValidationError):
        Settings(trusted_proxy_cidrs="10.0.0.0/33")


@pytest.mark.parametrize("environment", [Environment.STAGING, Environment.PRODUCTION])
def test_production_email_settings_are_checked(environment: Environment) -> None:
    check_email_settings(EmailSettings(**PRODUCTION_EMAIL), environment)
    check_email_settings(
        EmailSettings(**PRODUCTION_EMAIL, smtp_password=SecretStr("x"), smtp_starttls=True),
        environment,
    )
    bad: list[tuple[dict[str, Any], str]] = [
        ({**PRODUCTION_EMAIL, "smtp_password": SecretStr("x")}, "unencrypted"),
        ({**PRODUCTION_EMAIL, "smtp_host": "127.0.0.1"}, "SMTP_HOST"),
        ({"smtp_host": "smtp.example.org"}, "EMAIL_FROM_ADDRESS"),
        ({**PRODUCTION_EMAIL, "smtp_host": "smtp.invalid"}, "placeholder"),
        ({**PRODUCTION_EMAIL, "smtp_host": "mail.go-live.test"}, "placeholder"),
        ({**PRODUCTION_EMAIL, "smtp_host": "localhost"}, "placeholder"),
        ({**PRODUCTION_EMAIL, "smtp_host": "::1"}, "placeholder"),
        ({**PRODUCTION_EMAIL, "smtp_host": "169.254.169.254"}, "placeholder"),
        ({**PRODUCTION_EMAIL, "email_transport": "memory"}, "memory"),
    ]
    for values, message in bad:
        with pytest.raises(EmailConfigError, match=message):
            check_email_settings(EmailSettings(**values), environment)


def test_an_in_cluster_service_name_is_a_real_smtp_host() -> None:
    # Local staging runs with environment=staging and sends to the in-cluster Mailpit.
    check_email_settings(
        EmailSettings(**{**PRODUCTION_EMAIL, "smtp_host": "pathcreators-mailpit"}),
        Environment.STAGING,
    )


def test_placeholders_are_fine_locally() -> None:
    check_email_settings(EmailSettings(smtp_host="smtp.invalid"), Environment.LOCAL)


def test_development_email_defaults_are_fine() -> None:
    for environment in (Environment.LOCAL, Environment.TEST):
        check_email_settings(EmailSettings(smtp_password=SecretStr("x")), environment)


class _Broken:
    async def send(self, message: EmailMessage) -> None:
        raise EmailDeliveryError("SMTP delivery failed: ConnectionRefusedError")

    async def close(self) -> None:
        return None


async def test_email_failures_are_counted_and_hooked(caplog: pytest.LogCaptureFixture) -> None:
    seen: list[str] = []
    service = EmailService(_Broken(), on_failure=seen.append)
    message = EmailMessage(to="maya@example.org", subject="123456 is your code", text="123456")
    for _ in range(2):
        with pytest.raises(EmailDeliveryError):
            await service.send(message)
    assert service.failures == 2
    assert seen == ["SMTP delivery failed: ConnectionRefusedError"] * 2
    errors = [r for r in caplog.records if r.levelname == "ERROR"]
    assert errors
    assert all("maya" not in r.getMessage() and "123456" not in r.getMessage() for r in errors)


async def test_rate_limits_fail_closed_when_redis_is_down() -> None:
    limiter = RedisRateLimiter.from_url("redis://127.0.0.1:1/0", fail_open=False)
    try:
        with pytest.raises(RateLimitUnavailableError):
            await limiter.hit("k", 1, 60)
    finally:
        await limiter.close()
