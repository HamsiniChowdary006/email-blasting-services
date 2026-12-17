from tests.fakes.campaigns import CampaignEnvOptions, make_campaign_env
from tests.fakes.user_config import sample_user_config

from mailer.application.campaigns import (
    save_template,
    schedule_campaign,
    upload_list,
)
from mailer.application.campaigns_types import CampaignFailureKind
from mailer.domain.errors import Err, Ok
from mailer.domain.records import CampaignStatus
from mailer.domain.user_config import UserConfig


def impersonating_config() -> UserConfig:
    return sample_user_config(from_name="SBI Official")


def test_save_template_blocks_impersonation_and_flags_account() -> None:
    env = make_campaign_env()

    result = save_template(env.deps, "Your SBI account is blocked", "Verify now")

    assert isinstance(result, Err)
    assert result.error.screening
    assert result.error.screening[0].organization == "State Bank of India"
    assert env.template.get() is None
    blocked = [
        entry for entry in env.audit.entries if entry.action == "impersonation_blocked"
    ]
    assert len(blocked) == 1
    assert blocked[0].detail["stage"] == "template_save"
    assert blocked[0].detail["organization"] == "State Bank of India"


def test_save_template_allows_generic_brand_mention() -> None:
    env = make_campaign_env()

    result = save_template(
        env.deps,
        "Amazon rainforest tour photos",
        "We trekked the Amazon basin last week.",
    )

    assert isinstance(result, Ok)
    assert env.template.get() is not None


def test_save_template_blocks_impersonating_display_name() -> None:
    env = make_campaign_env(CampaignEnvOptions(user_config=impersonating_config()))

    result = save_template(env.deps, "Following up", "A short note.")

    assert isinstance(result, Err)
    assert result.error.screening[0].field.value == "display_name"


def test_schedule_blocks_impersonation_snapshot_and_does_not_queue() -> None:
    env = make_campaign_env()
    env.template.save(
        "Income Tax refund notice", "Verify your bank details.", env.clock.now()
    )
    uploaded = upload_list(env.deps, "list.csv", b"ignored")
    assert isinstance(uploaded, Ok)

    result = schedule_campaign(env.deps, uploaded.value.campaign.id)

    assert isinstance(result, Err)
    assert result.error.kind is CampaignFailureKind.IMPERSONATION_BLOCKED
    assert result.error.screening[0].organization == "Income Tax Department"
    campaign = env.campaigns.get(uploaded.value.campaign.id)
    assert campaign is not None
    assert campaign.status is CampaignStatus.DRAFT
    blocked = [
        entry for entry in env.audit.entries if entry.action == "impersonation_blocked"
    ]
    assert len(blocked) == 1
    assert blocked[0].detail["stage"] == "campaign_queue"


def test_schedule_allows_legitimate_campaign() -> None:
    env = make_campaign_env()
    uploaded = upload_list(env.deps, "list.csv", b"ignored")
    assert isinstance(uploaded, Ok)

    result = schedule_campaign(env.deps, uploaded.value.campaign.id)

    assert isinstance(result, Ok)
    assert result.value.status is CampaignStatus.SCHEDULED


def test_screening_identity_follows_saved_user_config() -> None:
    env = make_campaign_env()
    assert isinstance(save_template(env.deps, "Following up", "A short note."), Ok)

    env.user_config.config = impersonating_config()
    result = save_template(env.deps, "Following up", "A short note.")

    assert isinstance(result, Err)
    assert result.error.screening[0].field.value == "display_name"


def test_matching_business_domain_exempts_protected_organization() -> None:
    config = sample_user_config(
        business_name="State Bank of India",
        business_domain="sbi.co.in",
        from_name="SBI Official",
        from_address="sender@send.sbi.co.in",
    )
    env = make_campaign_env(CampaignEnvOptions(user_config=config))

    result = save_template(env.deps, "Your SBI account update", "A short note.")

    assert isinstance(result, Ok)


def test_save_template_screens_content_without_user_config() -> None:
    env = make_campaign_env()
    env.user_config.config = None

    result = save_template(env.deps, "Your SBI account is blocked", "Verify now")

    assert isinstance(result, Err)
    assert result.error.screening[0].organization == "State Bank of India"
    assert env.template.get() is None
