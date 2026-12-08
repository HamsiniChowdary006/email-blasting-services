import logging
from collections.abc import Callable
from datetime import datetime
from threading import Event, Thread

from mailer.domain.ports import Clock

DEFAULT_INTERVAL_SECONDS = 5.0
DEFAULT_STOP_TIMEOUT_SECONDS = 10.0

logger = logging.getLogger(__name__)


class Worker:
    def __init__(
        self,
        run_tick: Callable[[], None],
        recover: Callable[[], None],
        clock: Clock,
        interval_seconds: float = DEFAULT_INTERVAL_SECONDS,
    ) -> None:
        self._run_tick = run_tick
        self._recover = recover
        self._clock = clock
        self._interval_seconds = interval_seconds
        self._stop_event = Event()
        self._thread: Thread | None = None
        self._heartbeat: datetime | None = None

    @property
    def heartbeat(self) -> datetime | None:
        return self._heartbeat

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self.is_alive():
            return
        self._stop_event.clear()
        self._thread = Thread(target=self._run, name="mailer-worker", daemon=True)
        self._thread.start()

    def stop(self, timeout_seconds: float = DEFAULT_STOP_TIMEOUT_SECONDS) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout_seconds)

    def run_once(self) -> None:
        try:
            self._run_tick()
        except Exception as error:
            logger.error(
                "Sending worker tick failed (%s); running startup recovery.",
                type(error).__name__,
            )
            self._recover_safely()
        self._heartbeat = self._clock.now()

    def _run(self) -> None:
        self._recover_safely()
        self._heartbeat = self._clock.now()
        while not self._stop_event.is_set():
            self.run_once()
            self._stop_event.wait(self._interval_seconds)

    def _recover_safely(self) -> None:
        try:
            self._recover()
        except Exception as error:
            logger.error(
                "Sending worker startup recovery failed (%s).",
                type(error).__name__,
            )
