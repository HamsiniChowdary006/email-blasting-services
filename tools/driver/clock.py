from datetime import datetime, timedelta


class MutableClock:
    def __init__(self, start: datetime) -> None:
        self._now = start

    def now(self) -> datetime:
        return self._now

    def advance(self, delta: timedelta) -> None:
        self._now += delta

    def set_to(self, moment: datetime) -> None:
        self._now = moment
