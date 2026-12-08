import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import RLock

from mailer.domain.errors import ProgrammerError

MINIMUM_SQLITE_VERSION = (3, 37, 0)
BUSY_TIMEOUT_MILLISECONDS = 5000


class Database:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(
            path, isolation_level=None, check_same_thread=False
        )
        self.connection.row_factory = sqlite3.Row
        self.lock = RLock()
        self.depth = 0
        self._configure()

    def _configure(self) -> None:
        if sqlite3.sqlite_version_info < MINIMUM_SQLITE_VERSION:
            self.connection.close()
            raise ProgrammerError("SQLite 3.37 or newer is required.")
        with self.lock:
            self.connection.execute("PRAGMA journal_mode=WAL")
            self.connection.execute("PRAGMA synchronous=FULL")
            self.connection.execute("PRAGMA foreign_keys=ON")
            self.connection.execute("PRAGMA busy_timeout=5000")

    @contextmanager
    def transaction(self) -> Iterator[None]:
        with self.lock:
            outer = self.depth == 0
            if outer:
                self.connection.execute("BEGIN IMMEDIATE")
            self.depth += 1
            try:
                yield
            except BaseException:
                self.depth -= 1
                if outer:
                    self.connection.execute("ROLLBACK")
                raise
            else:
                self.depth -= 1
                if outer:
                    self.connection.execute("COMMIT")

    def ping(self) -> bool:
        try:
            row = self.connection.execute("SELECT 1").fetchone()
        except sqlite3.Error:
            return False
        return row is not None

    def close(self) -> None:
        with self.lock:
            self.connection.close()
