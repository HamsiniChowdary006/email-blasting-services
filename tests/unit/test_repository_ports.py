import inspect

from tests.fakes.auth import (
    FakeOtpChallengeRepository,
    FakeRateLimiter,
    FakeSessionRepository,
    FakeUserRepository,
)
from tests.fakes.repositories import (
    FakeImportSkipRepository,
    FakeRecipientRepository,
)
from tests.fakes.ses import StubSesClient
from tests.fakes.system import FakePasswordHasher

from mailer.domain import ports
from mailer.infra.db.import_skip_repository import SqliteImportSkipRepository
from mailer.infra.db.otp_repository import SqliteOtpChallengeRepository
from mailer.infra.db.recipient_repository import SqliteRecipientRepository
from mailer.infra.db.session_repository import SqliteSessionRepository
from mailer.infra.db.user_repository import SqliteUserRepository
from mailer.infra.files.csv_export import CsvExporter
from mailer.infra.mail.fake_gateway import FakeMailGateway
from mailer.infra.mail.ses_gateway import SesMailGateway
from mailer.infra.system.passwords import Argon2PasswordHasher

MAX_PORT_PARAMETERS = 5

PORT_TYPES = (
    ports.Transactions,
    ports.CampaignRepository,
    ports.RecipientRepository,
    ports.SuppressionRepository,
    ports.TemplateRepository,
    ports.AppStateRepository,
    ports.AuditRepository,
    ports.ProviderEventRepository,
    ports.UserRepository,
    ports.OtpChallengeRepository,
    ports.SessionRepository,
    ports.RateLimiter,
    ports.ImportSkipRepository,
    ports.PasswordHasher,
    ports.CsvExporter,
    ports.IdentityChecker,
)


def port_method_names(port_type: type[object]) -> tuple[str, ...]:
    return tuple(
        name
        for name, member in port_type.__dict__.items()
        if callable(member) and not name.startswith("_")
    )


def test_port_methods_have_at_most_five_parameters_including_self() -> None:
    for port_type in PORT_TYPES:
        for method in port_type.__dict__.values():
            if callable(method):
                assert len(inspect.signature(method).parameters) <= MAX_PORT_PARAMETERS


def test_recipient_port_includes_reschedule_and_claim_counting() -> None:
    names = port_method_names(ports.RecipientRepository)

    assert "reschedule" in names
    assert "count_claimed_between" in names


def test_recipient_implementations_cover_every_port_method() -> None:
    names = port_method_names(ports.RecipientRepository)

    for name in names:
        assert callable(getattr(SqliteRecipientRepository, name))
        assert callable(getattr(FakeRecipientRepository, name))


def test_auth_implementations_cover_every_port_method() -> None:
    pairs = (
        (ports.UserRepository, SqliteUserRepository, FakeUserRepository),
        (
            ports.OtpChallengeRepository,
            SqliteOtpChallengeRepository,
            FakeOtpChallengeRepository,
        ),
        (ports.SessionRepository, SqliteSessionRepository, FakeSessionRepository),
    )

    for port_type, sqlite_type, fake_type in pairs:
        for name in port_method_names(port_type):
            assert callable(getattr(sqlite_type, name))
            assert callable(getattr(fake_type, name))


def test_import_skip_implementations_cover_every_port_method() -> None:
    for name in port_method_names(ports.ImportSkipRepository):
        assert callable(getattr(SqliteImportSkipRepository, name))
        assert callable(getattr(FakeImportSkipRepository, name))


def test_password_hasher_implementations_cover_every_port_method() -> None:
    for name in port_method_names(ports.PasswordHasher):
        assert callable(getattr(Argon2PasswordHasher, name))
        assert callable(getattr(FakePasswordHasher, name))


def test_csv_exporter_covers_every_port_method() -> None:
    for name in port_method_names(ports.CsvExporter):
        assert callable(getattr(CsvExporter, name))


def test_identity_checker_gateways_cover_every_port_method() -> None:
    ses_gateway = SesMailGateway(StubSesClient())
    for name in port_method_names(ports.IdentityChecker):
        assert callable(getattr(FakeMailGateway, name))
        assert callable(getattr(ses_gateway, name))


def test_rate_limiter_fake_covers_the_port() -> None:
    for name in port_method_names(ports.RateLimiter):
        assert callable(getattr(FakeRateLimiter, name))
