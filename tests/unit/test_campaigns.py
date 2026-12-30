from datetime import time, timedelta
from zoneinfo import ZoneInfo

from tests.fakes.campaigns import CampaignEnv, CampaignEnvOptions, make_campaign_env

from mailer.application.campaigns import (
    DEFAULT_TEMPLATE_BODY,
    DEFAULT_TEMPLATE_SUBJECT,
    campaigns_export,
    contacts_export,
    current_draft,
    current_template,
    reset_template,
    review,
    save_template,
    schedule_campaign,
    upload_list,
)
from mailer.application.campaigns_types import CampaignFailureKind
from mailer.domain.errors import Err, Ok
from mailer.domain.import_types import ImportFileErrorKind, SkipReason
from mailer.domain.records import CampaignStatus, SuppressionReason
from mailer.domain.rendering import RenderErrorKind
from mailer.domain.schedule_types import SchedulerConfig
from mailer.domain.states import RecipientStatus
from mailer.domain.values import CampaignId, email_address

KEPT_COUNT = 2
RECIPIENT_COUNT = 3
SHA256_HEX_LENGTH = 64


def audit_actions(env: CampaignEnv) -> list[str]:
    return [entry.action for entry in env.audit.entries]


def test_save_template_suggests_a_close_placeholder() -> None:
    env = make_campaign_env()

    result = save_template(env.deps, "Hello {{firstname}}", "Body")

    assert isinstance(result, Err)
    assert result.error.kind is RenderErrorKind.UNKNOWN_PLACEHOLDER
    assert result.error.placeholder == "firstname"
    assert result.error.suggestion == "first_name"
    assert env.template.get() is None


def test_save_template_malformed_placeholder_has_no_suggestion() -> None:
    env = make_campaign_env()

    result = save_template(env.deps, "Hello", "Hi {{first_name}")

    assert isinstance(result, Err)
    assert result.error.kind is RenderErrorKind.MALFORMED_PLACEHOLDER
    assert result.error.suggestion is None


def test_save_template_rejects_empty_subject_and_body() -> None:
    env = make_campaign_env()

    subject_result = save_template(env.deps, "  ", "Body")
    body_result = save_template(env.deps, "Subject", " ")

    assert isinstance(subject_result, Err)
    assert subject_result.error.kind is RenderErrorKind.EMPTY_SUBJECT
    assert isinstance(body_result, Err)
    assert body_result.error.kind is RenderErrorKind.EMPTY_BODY


def test_save_template_rejects_subject_header_injection() -> None:
    env = make_campaign_env()

    result = save_template(env.deps, "Hello\nBcc: x@example.com", "Body")

    assert isinstance(result, Err)
    assert result.error.kind is RenderErrorKind.SUBJECT_HEADER_INJECTION


def test_save_template_persists_and_audits() -> None:
    env = make_campaign_env()

    result = save_template(env.deps, "  Hello {{first_name}}  ", "Hi {{company}}")

    assert isinstance(result, Ok)
    assert result.value.subject == "Hello {{first_name}}"
    stored = env.template.get()
    assert stored is not None
    assert stored.body_text == "Hi {{company}}"
    assert "template_saved" in audit_actions(env)


def test_current_template_falls_back_to_the_default_copy() -> None:
    env = make_campaign_env()

    template = current_template(env.deps)

    assert template.subject == DEFAULT_TEMPLATE_SUBJECT
    assert template.body_text == DEFAULT_TEMPLATE_BODY


def test_reset_template_restores_the_default_copy() -> None:
    env = make_campaign_env()
    save_template(env.deps, "Changed", "Changed body")

    result = reset_template(env.deps)

    assert isinstance(result, Ok)
    assert result.value.subject == DEFAULT_TEMPLATE_SUBJECT
    assert result.value.body_text == DEFAULT_TEMPLATE_BODY
    assert "template_reset" in audit_actions(env)


def test_upload_creates_a_draft_with_snapshot_recipients_and_skips() -> None:
    env = make_campaign_env(
        CampaignEnvOptions(
            rows=(
                ("jane@example.com", "Jane", "Doe", "Acme", "cold"),
                ("JANE@example.com", "Janet", "Doe", "Acme", "cold"),
                ("bad-address", "Bad", "", "", ""),
                ("bob@example.com", "Bob", "Smith", "Globex", "opt_in"),
            )
        )
    )
    save_template(env.deps, "Saved subject", "Saved body {{first_name}}")

    result = upload_list(env.deps, "December List.csv", b"data")

    assert isinstance(result, Ok)
    campaign = result.value.campaign
    assert campaign.status is CampaignStatus.DRAFT
    assert campaign.name == "December List"
    assert campaign.subject_snapshot == "Saved subject"
    assert campaign.body_snapshot == "Saved body {{first_name}}"
    assert len(result.value.report.kept) == KEPT_COUNT
    assert result.value.report.count_skipped(SkipReason.DUPLICATE) == 1
    assert result.value.report.count_skipped(SkipReason.INVALID_EMAIL) == 1
    stored_skips = env.skips.list_for_campaign(campaign.id)
    assert len(stored_skips) == KEPT_COUNT
    rows = env.recipients.list_for_campaign(campaign.id)
    assert [row.status for row in rows] == [
        RecipientStatus.PENDING,
        RecipientStatus.PENDING,
    ]
    uploaded = [entry for entry in env.audit.entries if entry.action == "list_uploaded"]
    assert uploaded[0].detail["kept"] == "2"
    assert uploaded[0].detail["skipped"] == "2"


def test_upload_filters_suppressed_addresses() -> None:
    env = make_campaign_env()
    parsed = email_address("jane@example.com")
    assert isinstance(parsed, Ok)
    env.suppressions.add(
        parsed.value, SuppressionReason.UNSUBSCRIBED, env.clock.now(), None
    )

    result = upload_list(env.deps, "list.csv", b"data")

    assert isinstance(result, Ok)
    assert [row.email.value for row in result.value.report.kept] == [
        "bob@example.com",
        "carol@example.com",
    ]
    assert result.value.report.count_skipped(SkipReason.SUPPRESSED) == 1


def test_upload_cancels_the_previous_draft() -> None:
    env = make_campaign_env()
    first = upload_list(env.deps, "first.csv", b"data")
    assert isinstance(first, Ok)

    second = upload_list(env.deps, "second.csv", b"data")

    assert isinstance(second, Ok)
    first_campaign = env.campaigns.get(first.value.campaign.id)
    assert first_campaign is not None
    assert first_campaign.status is CampaignStatus.CANCELLED
    first_rows = env.recipients.list_for_campaign(first.value.campaign.id)
    assert all(row.status is RecipientStatus.CANCELLED for row in first_rows)
    draft = current_draft(env.deps)
    assert draft is not None
    assert draft.id == second.value.campaign.id


def test_upload_import_failure_creates_nothing() -> None:
    env = make_campaign_env(
        CampaignEnvOptions(rows=(("Jane",),), headers=("name", "company"))
    )

    result = upload_list(env.deps, "list.csv", b"data")

    assert isinstance(result, Err)
    assert result.error.kind is ImportFileErrorKind.MISSING_EMAIL_COLUMN
    assert current_draft(env.deps) is None


def test_upload_name_comes_from_the_filename_stem() -> None:
    env = make_campaign_env()

    result = upload_list(env.deps, "folder/claims-2026.xlsx", b"data")

    assert isinstance(result, Ok)
    assert result.value.campaign.name == "claims-2026"
    assert result.value.campaign.source_filename == "folder/claims-2026.xlsx"


def test_review_renders_the_first_recipient_preview_and_plan() -> None:
    env = make_campaign_env()
    upload = upload_list(env.deps, "list.csv", b"data")
    assert isinstance(upload, Ok)

    result = review(env.deps, upload.value.campaign.id)

    assert isinstance(result, Ok)
    preview = result.value.preview
    assert preview.to.value == "jane@example.com"
    assert "Jane" in preview.text_body
    assert "Unsubscribe: https://mailer.example.com/unsubscribe/" in preview.text_body
    assert "1 Main Street" in preview.text_body
    assert result.value.recipient_count == RECIPIENT_COUNT
    assert sum(day.count for day in result.value.days) == RECIPIENT_COUNT
    assert result.value.unplaced == 0
    for day in result.value.days:
        assert day.first_at <= day.last_at


def test_review_failures_are_typed() -> None:
    env = make_campaign_env()
    missing = review(env.deps, CampaignId(999))
    assert isinstance(missing, Err)
    assert missing.error.kind is CampaignFailureKind.NOT_FOUND

    empty_env = make_campaign_env(CampaignEnvOptions(rows=(("bad", "B", "", "", ""),)))
    upload = upload_list(empty_env.deps, "list.csv", b"data")
    assert isinstance(upload, Ok)
    empty = review(empty_env.deps, upload.value.campaign.id)
    assert isinstance(empty, Err)
    assert empty.error.kind is CampaignFailureKind.NO_RECIPIENTS


def test_schedule_assigns_times_sets_first_send_day_and_audits() -> None:
    env = make_campaign_env()
    upload = upload_list(env.deps, "list.csv", b"data")
    assert isinstance(upload, Ok)
    campaign_id = upload.value.campaign.id

    result = schedule_campaign(env.deps, campaign_id)

    assert isinstance(result, Ok)
    assert result.value.status is CampaignStatus.SCHEDULED
    rows = env.recipients.list_for_campaign(campaign_id)
    assert all(row.status is RecipientStatus.SCHEDULED for row in rows)
    assert all(row.send_at is not None for row in rows)
    assert env.app_state.get().first_send_day is not None
    scheduled = [
        entry for entry in env.audit.entries if entry.action == "campaign_scheduled"
    ]
    assert scheduled[0].detail["total"] == "3"
    assert int(scheduled[0].detail["days"]) >= 1


def test_schedule_twice_fails_as_not_draft() -> None:
    env = make_campaign_env()
    upload = upload_list(env.deps, "list.csv", b"data")
    assert isinstance(upload, Ok)
    campaign_id = upload.value.campaign.id
    schedule_campaign(env.deps, campaign_id)

    result = schedule_campaign(env.deps, campaign_id)

    assert isinstance(result, Err)
    assert result.error.kind is CampaignFailureKind.NOT_DRAFT


def test_schedule_unplaced_recipients_fail_without_changes() -> None:
    config = SchedulerConfig(
        timezone=ZoneInfo("UTC"),
        window_start=time(8),
        window_end=time(18),
        sending_days=(0,),
        daily_cap=1,
        min_batch=2,
        max_batch=5,
        min_gap_seconds=20,
        max_per_hour=75,
        ramp_caps=(1,),
        ramp_enabled=False,
    )
    rows = tuple((f"user{index}@example.com", "U", "", "", "") for index in range(12))
    env = make_campaign_env(CampaignEnvOptions(rows=rows, config=config))
    upload = upload_list(env.deps, "list.csv", b"data")
    assert isinstance(upload, Ok)
    campaign_id = upload.value.campaign.id

    result = schedule_campaign(env.deps, campaign_id)

    assert isinstance(result, Err)
    assert result.error.kind is CampaignFailureKind.UNPLACED
    assert result.error.count > 0
    campaign = env.campaigns.get(campaign_id)
    assert campaign is not None
    assert campaign.status is CampaignStatus.DRAFT
    stored = env.recipients.list_for_campaign(campaign_id)
    assert all(row.status is RecipientStatus.PENDING for row in stored)


def test_schedule_after_time_passes_uses_the_remaining_window() -> None:
    env = make_campaign_env()
    env.clock.value += timedelta(hours=4)
    upload = upload_list(env.deps, "list.csv", b"data")
    assert isinstance(upload, Ok)

    result = schedule_campaign(env.deps, upload.value.campaign.id)

    assert isinstance(result, Ok)
    rows = env.recipients.list_for_campaign(upload.value.campaign.id)
    assert all(
        row.send_at is not None and row.send_at >= env.clock.now() for row in rows
    )


def test_schedule_without_user_config_fails_without_changes() -> None:
    env = make_campaign_env()
    uploaded = upload_list(env.deps, "list.csv", b"email\njane@example.com\n")
    assert isinstance(uploaded, Ok)
    env.user_config.config = None

    result = schedule_campaign(env.deps, uploaded.value.campaign.id)

    assert isinstance(result, Err)
    assert result.error.kind is CampaignFailureKind.NOT_CONFIGURED
    campaign = env.campaigns.get(uploaded.value.campaign.id)
    assert campaign is not None
    assert campaign.status is CampaignStatus.DRAFT


def test_send_now_assigns_due_immediately_and_audits_timing() -> None:
    env = make_campaign_env()
    upload = upload_list(env.deps, "list.csv", b"data")
    assert isinstance(upload, Ok)
    campaign_id = upload.value.campaign.id

    result = schedule_campaign(env.deps, campaign_id, immediate=True)

    assert isinstance(result, Ok)
    rows = env.recipients.list_for_campaign(campaign_id)
    assert all(row.send_at == env.clock.now() for row in rows)
    scheduled = [
        entry for entry in env.audit.entries if entry.action == "campaign_scheduled"
    ]
    assert scheduled[0].detail["timing"] == "immediate"


def test_contacts_export_dedupes_across_campaigns_and_audits() -> None:
    env = make_campaign_env()
    first = upload_list(env.deps, "first.csv", b"data")
    assert isinstance(first, Ok)
    second = upload_list(env.deps, "second.csv", b"data")
    assert isinstance(second, Ok)

    contacts = contacts_export(env.deps)
    campaigns = campaigns_export(env.deps)

    assert contacts.count("jane@example.com") == 1
    assert "bob@example.com,Bob,Smith,Globex,opt_in" in contacts
    assert "first" in campaigns
    assert "second" in campaigns
    exported = [e for e in env.audit.entries if e.action == "data_exported"]
    assert [e.detail["kind"] for e in exported] == ["contacts", "campaigns"]


def test_upload_audit_log_records_file_fingerprint_without_recipients() -> None:
    env = make_campaign_env()

    result = upload_list(env.deps, "folder/December List.csv", b"data")

    assert isinstance(result, Ok)
    uploaded = [e for e in env.audit.entries if e.action == "list_uploaded"]
    assert uploaded[0].detail["filename"] == "December List.csv"
    assert uploaded[0].detail["bytes"] == "4"
    assert len(uploaded[0].detail["sha256"]) == SHA256_HEX_LENGTH
    assert "jane@example.com" not in str(uploaded[0].detail)


def test_rejected_upload_is_audit_logged_with_reason() -> None:
    env = make_campaign_env(
        CampaignEnvOptions(rows=(("Jane",),), headers=("name", "company"))
    )

    result = upload_list(env.deps, "list.csv", b"data")

    assert isinstance(result, Err)
    rejected = [e for e in env.audit.entries if e.action == "list_upload_rejected"]
    assert rejected[0].detail["reason"] == "missing_email_column"
    assert rejected[0].detail["filename"] == "list.csv"
