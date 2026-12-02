"""How an upstream's health reads on the admin screens (#41)."""

from pathcreators.gateway.providers.health import HealthState, status_label


def test_a_new_upstream_is_not_checked_yet_rather_than_healthy() -> None:
    assert status_label(None, 100.0) is None
    assert status_label(HealthState(), 100.0) is None


def test_served_failing_and_recovering() -> None:
    assert status_label(HealthState(served=3), 100.0) == "closed"
    assert status_label(HealthState(failures=1, open_until=200.0), 100.0) == "open"
    assert status_label(HealthState(failures=1, open_until=50.0), 100.0) == "half-open"
