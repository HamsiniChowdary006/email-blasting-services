import inspect

from mailer.domain import ports

MAX_PORT_PARAMETERS = 5


def test_port_methods_have_at_most_five_parameters_including_self() -> None:
    port_types = (
        ports.Transactions,
        ports.CampaignRepository,
        ports.RecipientRepository,
        ports.SuppressionRepository,
        ports.TemplateRepository,
        ports.AppStateRepository,
        ports.AuditRepository,
        ports.ProviderEventRepository,
    )

    for port_type in port_types:
        for method in port_type.__dict__.values():
            if callable(method):
                assert len(inspect.signature(method).parameters) <= MAX_PORT_PARAMETERS
