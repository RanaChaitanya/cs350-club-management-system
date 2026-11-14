"""
Periodic jobs for time-based rules (pickup expiry, overdue detection, reminders).

Registering a job: decorate a function in a `jobs.py` module of any installed
app. The module is imported automatically when the scheduler starts.

    from core.scheduler import periodic_job

    @periodic_job(minutes=5)
    def expire_pickups(now):
        ...

Scheduler checks every 60 seconds (argument --tick) which jobs are due.
A job runs right after the scheduler starts, then again each time 
its interval has passed since its previous run. `now` is the
current time in utc(timezone aware)
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

logger = logging.getLogger(__name__)

JobFunc = Callable[[datetime], None]


@dataclass
class Job:
    name: str
    func: JobFunc
    interval: timedelta
    last_run: datetime | None = None

    def is_due(self, now: datetime) -> bool:
        return self.last_run is None or now - self.last_run >= self.interval


class JobRegistry:
    def __init__(self):
        self._jobs: dict[str, Job] = {}

    @property
    def jobs(self) -> list[Job]:
        return list(self._jobs.values())

    def register(self, func: JobFunc, interval: timedelta) -> None:
        name = f"{func.__module__}.{func.__qualname__}"
        self._jobs[name] = Job(name=name, func=func, interval=interval)

    def run_due(self, now: datetime) -> list[str]:
        """Run every due job and return the names of those that succeeded."""
        succeeded = []
        for job in self._jobs.values():
            if not job.is_due(now):
                continue
            # Marked before running, so a failing job is retried after its
            # interval rather than on every tick. A failure never stops others.
            job.last_run = now
            try:
                job.func(now)
            except Exception:
                logger.exception("Job %s failed", job.name)
            else:
                succeeded.append(job.name)
        return succeeded


registry = JobRegistry()


def periodic_job(*, minutes: int = 0, hours: int = 0):
    interval = timedelta(minutes=minutes, hours=hours)
    if interval <= timedelta(0):
        raise ValueError("periodic_job needs a positive interval, e.g. minutes=5.")

    def decorator(func: JobFunc) -> JobFunc:
        registry.register(func, interval)
        return func

    return decorator
