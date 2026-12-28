from datetime import UTC, datetime

from tests.fakes.messages import address
from tests.fakes.system import FakeClock
from tests.fakes.user_config import FakeUserConfigProvider

from mailer.application.status import StatusDeps, StatusItem, status_report
from mailer.domain.errors import Err, ErrorClass, Ok, Result, SendError
from mailer.domain.ports import AccountCheck, IdentityCheck
from mailer.domain.values import EmailAddress

NOW = datetime(2026, 3, 2, 8, tzinfo=UTC)
SENDER = address("sender@send.example.com")
CONFIG_ERROR = SendError(ErrorClass.CONFIGURATION, "AccessDenied", "Denied")
EXPECTED_KEYS = (
    "configuration",
    "sender_verified",
    "sending_approved",
    "authentication_records",
    "worker_running",
    "last_backup",
)


class StubIdentityChecker:
    def __init__(self) -> None:
        self.identity_result: Result[IdentityCheck, SendError] = Ok(
            IdentityCheck("sender@send.example.com", True, "SUCCESS", "SUCCESS")
        )
        self.account_result: Result[AccountCheck, SendError] = Ok(
            AccountCheck(True, True, "HEALTHY")
        )
        self.requested: list[EmailAddress | str] = []
        self.identity_results: dict[str, Result[IdentityCheck, SendError]] | None = None

    def identity_status(
        self, address_value: EmailAddress | str
    ) -> Result[IdentityCheck, SendError]:
        self.requested.append(address_value)
        if isinstance(self.identity_results, dict):
            return self.identity_results[str(address_value)]
        return self.identity_result

    def account_status(self) -> Result[AccountCheck, SendError]:
        return self.account_result


def make_deps(checker: StubIdentityChecker) -> StatusDeps:
    return StatusDeps(
        identity=checker,
        user_config=FakeUserConfigProvider(),
        worker_heartbeat_age=lambda: 1.0,
        last_backup_at=lambda: NOW,
        clock=FakeClock(NOW),
    )


def item(items: tuple[StatusItem, ...], key: str) -> StatusItem:
    return next(entry for entry in items if entry.key == key)


def test_status_report_all_items_ok() -> None:
    checker = StubIdentityChecker()

    items = status_report(make_deps(checker))

    assert tuple(entry.key for entry in items) == EXPECTED_KEYS
    assert all(entry.ok for entry in items)
    assert checker.requested == [str(SENDER)]
    assert item(items, "last_backup").at == NOW


def test_status_report_fake_gateway_details() -> None:
    checker = StubIdentityChecker()
    checker.identity_result = Ok(
        IdentityCheck("sender@send.example.com", True, "SUCCESS", "SUCCESS", True)
    )
    checker.account_result = Ok(AccountCheck(True, True, "HEALTHY", True))

    items = status_report(make_deps(checker))

    assert item(items, "sender_verified").detail == "fake"
    assert item(items, "sending_approved").detail == "fake"
    assert item(items, "authentication_records").detail == "fake"
    assert all(entry.ok for entry in items)


def test_status_report_unverified_sender_and_missing_dkim() -> None:
    checker = StubIdentityChecker()
    checker.identity_result = Ok(
        IdentityCheck("sender@send.example.com", False, "PENDING", "PENDING")
    )

    items = status_report(make_deps(checker))

    sender = item(items, "sender_verified")
    assert sender.ok is False
    assert sender.detail == "not_verified"
    records = item(items, "authentication_records")
    assert records.ok is False
    assert records.detail == "dkim_missing"


def test_status_report_sandbox_and_disabled_sending() -> None:
    checker = StubIdentityChecker()
    checker.account_result = Ok(AccountCheck(False, True, "HEALTHY"))
    sandbox = status_report(make_deps(checker))
    assert item(sandbox, "sending_approved").ok is False
    assert item(sandbox, "sending_approved").detail == "sandbox"

    checker.account_result = Ok(AccountCheck(True, False, "SHUTDOWN"))
    disabled = status_report(make_deps(checker))
    assert item(disabled, "sending_approved").ok is False
    assert item(disabled, "sending_approved").detail == "sending_disabled"


def test_status_report_identity_and_account_errors() -> None:
    checker = StubIdentityChecker()
    checker.identity_result = Err(CONFIG_ERROR)
    checker.account_result = Err(CONFIG_ERROR)

    items = status_report(make_deps(checker))

    assert item(items, "sender_verified").detail == "identity_error"
    assert item(items, "sender_verified").ok is False
    assert item(items, "authentication_records").detail == "identity_error"
    assert item(items, "sending_approved").detail == "account_error"
    assert item(items, "sending_approved").ok is False


def test_status_report_worker_states() -> None:
    checker = StubIdentityChecker()
    deps = make_deps(checker)
    unknown = StatusDeps(
        deps.identity, deps.user_config, lambda: None, lambda: NOW, deps.clock
    )
    stale = StatusDeps(
        deps.identity, deps.user_config, lambda: 90.0, lambda: NOW, deps.clock
    )

    assert item(status_report(unknown), "worker_running").detail == "worker_unknown"
    assert item(status_report(unknown), "worker_running").ok is False
    assert item(status_report(stale), "worker_running").detail == "worker_stale"
    assert item(status_report(stale), "worker_running").ok is False


def test_status_report_missing_backup_and_configuration() -> None:
    checker = StubIdentityChecker()
    deps = make_deps(checker)
    unconfigured = FakeUserConfigProvider()
    unconfigured.config = None
    broken = StatusDeps(
        deps.identity, unconfigured, lambda: 1.0, lambda: None, deps.clock
    )

    items = status_report(broken)

    assert item(items, "configuration").ok is False
    assert item(items, "configuration").detail == "not_configured"
    backup = item(items, "last_backup")
    assert backup.ok is False
    assert backup.detail == "no_backup"
    assert backup.at is None


def test_status_sender_verified_by_domain_identity() -> None:
    checker = StubIdentityChecker()
    checker.identity_results = {
        "sender@send.example.com": Err(CONFIG_ERROR),
        "send.example.com": Ok(
            IdentityCheck("send.example.com", True, "SUCCESS", "SUCCESS")
        ),
    }

    items = status_report(make_deps(checker))

    assert item(items, "sender_verified").ok is True
    assert item(items, "authentication_records").ok is True
    assert checker.requested == ["sender@send.example.com", "send.example.com"]
