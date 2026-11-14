from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone

from core import scheduler
from core.scheduler import JobRegistry, periodic_job

INTERVAL = timedelta(minutes=5)


@pytest.fixture
def now():
    return timezone.now()


@pytest.fixture
def registry(monkeypatch):
    """A fresh registry swapped in for the global one, so tests stay isolated."""
    fresh = JobRegistry()
    monkeypatch.setattr(scheduler, "registry", fresh)
    return fresh


def test_new_job_runs_on_first_check(registry, now):
    calls = []
    registry.register(calls.append, INTERVAL)

    registry.run_due(now)

    assert calls == [now]


def test_job_waits_for_its_interval(registry, now):
    calls = []
    registry.register(calls.append, INTERVAL)

    registry.run_due(now)
    registry.run_due(now + INTERVAL - timedelta(seconds=1))
    registry.run_due(now + INTERVAL)

    assert calls == [now, now + INTERVAL]


def test_failing_job_does_not_stop_others(registry, now, caplog):
    def broken(now):
        raise RuntimeError("boom")

    calls = []
    registry.register(broken, INTERVAL)
    registry.register(calls.append, INTERVAL)

    succeeded = registry.run_due(now)

    assert calls == [now]
    assert len(succeeded) == 1
    assert "broken failed" in caplog.text


def test_failing_job_is_retried_after_its_interval(registry, now):
    attempts = []

    def flaky(now):
        attempts.append(now)
        raise RuntimeError("boom")

    registry.register(flaky, INTERVAL)

    registry.run_due(now)
    registry.run_due(now + timedelta(seconds=1))
    registry.run_due(now + INTERVAL)

    assert attempts == [now, now + INTERVAL]


def test_periodic_job_rejects_non_positive_interval():
    with pytest.raises(ValueError):
        periodic_job()


def test_command_once_runs_discovered_jobs(registry):
    calls = []
    registry.register(calls.append, INTERVAL)

    call_command("scheduler", "--once")

    assert len(calls) == 1
