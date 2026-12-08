import inspect

from tests.fakes.repositories import FakeRecipientRepository

from mailer.domain import ports
from mailer.infra.db.recipient_repository import SqliteRecipientRepository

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
