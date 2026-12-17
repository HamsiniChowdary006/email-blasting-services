from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Protocol

from mailer.config import Settings
from mailer.domain.ports import Clock


class HeartbeatSource(Protocol):
    @property
    def heartbeat(self) -> datetime | None: ...


def worker_heartbeat_age(
    worker: HeartbeatSource | None, clock: Clock
) -> Callable[[], float | None]:
    return partial(_worker_heartbeat_age, worker, clock)


def zero_heartbeat_age() -> float | None:
    return 0.0


def _worker_heartbeat_age(worker: HeartbeatSource | None, clock: Clock) -> float | None:
    if worker is None or worker.heartbeat is None:
        return None
    return max((clock.now() - worker.heartbeat).total_seconds(), 0.0)


def last_backup_at(settings: Settings) -> datetime | None:
    directory = Path(settings.backup_directory)
    if not directory.is_dir():
        return None
    stamps = [entry.stat().st_mtime for entry in directory.iterdir() if entry.is_file()]
    if not stamps:
        return None
    return datetime.fromtimestamp(max(stamps), tz=UTC)


def heartbeat_for(
    worker: HeartbeatSource, clock: Clock, worker_enabled: bool
) -> partial[datetime | None]:
    if worker_enabled:
        return partial(_worker_heartbeat, worker)
    return partial(_current_heartbeat, clock)


def _worker_heartbeat(worker: HeartbeatSource) -> datetime | None:
    return worker.heartbeat


def _current_heartbeat(clock: Clock) -> datetime | None:
    return clock.now()
