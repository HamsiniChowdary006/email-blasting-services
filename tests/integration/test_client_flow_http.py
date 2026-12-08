import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from tests.fakes.http_client import HttpClient, RunningServer, csrf_token, login
from tests.fakes.web_env import WebEnv, make_web_env

from mailer.application.campaigns import current_draft
from mailer.application.sending import startup_recovery, tick
from mailer.domain.records import CampaignStatus, SuppressionReason
from mailer.domain.rendering import RenderedMessage
from mailer.domain.states import RecipientStatus
from mailer.domain.tokens import make_unsubscribe_token
from mailer.domain.values import CampaignId, EmailAddress
from mailer.infra.mail.fake_gateway import FakeGatewayCrash

HTTP_OK = 200
HTTP_REDIRECT = 303
MIN_REMAINING = 2
SECOND_CSV_RECIPIENTS = 2

CSV_TEXT = (
    "email,first_name,last_name,company,list_type\n"
    "jane@example.com,Jane,Doe,Acme,cold\n"
    "bob@example.com,Bob,Smith,Acme,cold\n"
    "jane@example.com,Jane,Doe,Acme,cold\n"
    "carol@example.com,Carol,Jones,Acme,cold\n"
    "not-an-email,X,Y,Acme,cold\n"
    "dave@example.com,Dave,Brown,Acme,opt_in\n"
    "erin@example.com,Erin,White,Acme,cold\n"
    "frank@example.com,Frank,Green,Acme,cold\n"
)

SECOND_CSV = (
    "email,first_name,last_name,company,list_type\n"
    "gina@example.com,Gina,Hall,Acme,cold\n"
    "henry@example.com,Henry,King,Acme,cold\n"
)


def marketing_deliveries(env: WebEnv) -> int:
    return sum(
        1
        for message in env.gateway.sent_messages
        if isinstance(message, RenderedMessage)
    )


def set_clock(env: WebEnv, hour: int, minute: int) -> None:
    env.clock.value = datetime(2026, 12, 8, hour, minute, tzinfo=UTC)


def advance_to(env: WebEnv, client: HttpClient, hour: int, minute: int) -> None:
    target = datetime(2026, 12, 8, hour, minute, tzinfo=UTC)
    while env.clock.now() < target:
        step = min(env.clock.now() + timedelta(minutes=45), target)
        env.clock.value = step
        client.request("GET", "/")


def campaign_id_from(body: str) -> CampaignId:
    match = re.search(r"/campaigns/(\d+)/skipped\.csv", body)
    assert match is not None
    return CampaignId(int(match.group(1)))


def save_template(client: HttpClient, body: str) -> int:
    page = client.request("GET", "/step1")
    response = client.request(
        "POST",
        "/template",
        {
            "subject": "Hello {{first_name}}",
            "body": body,
            "csrf_token": csrf_token(page.body),
        },
    )
    return response.status


def upload(client: HttpClient, filename: str, text: str) -> str:
    page = client.request("GET", "/step1")
    response = client.upload("/upload", filename, text.encode(), csrf_token(page.body))
    assert response.status == HTTP_OK
    return response.body


def schedule(client: HttpClient, campaign_id: CampaignId) -> None:
    page = client.request("GET", "/step2")
    assert page.status == HTTP_OK
    confirm = client.request(
        "POST",
        "/schedule/confirm",
        {"campaign_id": str(int(campaign_id)), "csrf_token": csrf_token(page.body)},
    )
    assert confirm.status == HTTP_OK
    done = client.request(
        "POST",
        "/schedule",
        {"campaign_id": str(int(campaign_id)), "csrf_token": csrf_token(confirm.body)},
    )
    assert done.status == HTTP_REDIRECT
    assert done.headers.get("Location") == "/?notice=scheduled"


def post_action(client: HttpClient, path: str, data: dict[str, str]) -> str:
    page = client.request("GET", "/")
    payload = dict(data)
    payload["csrf_token"] = csrf_token(page.body)
    response = client.request("POST", path, payload)
    assert response.status == HTTP_REDIRECT
    return response.headers.get("Location") or ""


def needs_review_recipient(env: WebEnv, campaign_id: CampaignId) -> int:
    for recipient in env.campaigns.recipients.list_for_campaign(campaign_id):
        if recipient.status is RecipientStatus.NEEDS_REVIEW:
            return int(recipient.id)
    raise AssertionError("no recipient needs review")


def crash_and_recover(env: WebEnv) -> None:
    env.gateway.crash_after_delivery_next()
    with pytest.raises(FakeGatewayCrash):
        tick(env.sending)
    assert startup_recovery(env.sending) >= 1


def exercise_template_and_upload(client: HttpClient) -> CampaignId:
    step1 = client.request("GET", "/step1")
    bad = client.request(
        "POST",
        "/template",
        {
            "subject": "Hello",
            "body": "Hi {{frist_name}}",
            "csrf_token": csrf_token(step1.body),
        },
    )
    assert bad.status == HTTP_OK
    assert "known placeholder" in bad.body
    assert "Did you mean {{first_name}}?" in bad.body
    assert save_template(client, "Hi {{first_name}}, your update.") == HTTP_REDIRECT

    report = upload(client, "claims.csv", CSV_TEXT)
    assert "5 people will be emailed." in report
    assert "3 skipped:" in report
    assert "1 duplicates" in report
    assert "4 cold, 1 opted in." in report
    campaign_id = campaign_id_from(report)

    skipped = client.request("GET", f"/campaigns/{int(campaign_id)}/skipped.csv")
    assert skipped.status == HTTP_OK
    assert "row,email,reason,detail" in skipped.body
    assert "carol@example.com,suppressed" in skipped.body
    assert "not-an-email,invalid_email" in skipped.body

    step2 = client.request("GET", "/step2")
    assert step2.status == HTTP_OK
    assert "Hi Jane, your update." in step2.body
    assert "1 Main Street, Springfield, IL 62701" in step2.body
    assert "Unsubscribe" in step2.body
    assert "5 emails will be sent individually" in step2.body
    return campaign_id


def test_full_client_flow_over_http(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        env.campaigns.suppressions.add(
            EmailAddress("carol@example.com"),
            SuppressionReason.MANUAL,
            env.clock.now(),
            None,
        )
        with RunningServer(env.app) as client:
            assert login(client, env).status == HTTP_REDIRECT
            campaign_id = exercise_template_and_upload(client)
            schedule(client, campaign_id)
            home = client.request("GET", "/?notice=scheduled")
            assert "Your emails are scheduled." in home.body
            assert "Scheduled" in home.body

            exercise_sending_pause_resume(env, client, campaign_id)
            exercise_needs_review(env, client, campaign_id)
            exercise_unsubscribe_and_cancel(env, client, campaign_id)
    finally:
        env.database.close()


def exercise_sending_pause_resume(
    env: WebEnv, client: HttpClient, campaign_id: CampaignId
) -> None:
    scheduled_times = sorted(
        recipient.send_at
        for recipient in env.campaigns.recipients.list_for_campaign(campaign_id)
        if recipient.send_at is not None
    )
    assert scheduled_times
    env.clock.value = scheduled_times[0] + timedelta(minutes=1)
    first_tick = tick(env.sending)
    assert first_tick.sent >= 1
    sent_after_first = marketing_deliveries(env)
    assert sent_after_first == first_tick.sent

    assert post_action(client, "/pause", {}) == "/?notice=paused"
    later = env.clock.now() + timedelta(minutes=90)
    advance_to(env, client, later.hour, later.minute)
    paused_tick = tick(env.sending)
    assert paused_tick.idle_reason == "paused"
    assert marketing_deliveries(env) == sent_after_first

    assert post_action(client, "/resume", {}) == "/?notice=resumed"
    remaining = [
        recipient
        for recipient in env.campaigns.recipients.list_for_campaign(campaign_id)
        if recipient.status is RecipientStatus.SCHEDULED
    ]
    assert len(remaining) >= MIN_REMAINING
    assert all(
        recipient.send_at is not None and recipient.send_at > env.clock.now()
        for recipient in remaining
    )
    assert len({recipient.send_at for recipient in remaining}) == len(remaining)
    assert tick(env.sending).sent == 0

    crash_times = [(17, 0), (17, 40), (17, 50), (17, 55)]
    env.campaigns.recipients.reschedule(
        [
            (recipient.id, datetime(2026, 12, 8, hour, minute, tzinfo=UTC))
            for recipient, (hour, minute) in zip(remaining, crash_times, strict=False)
        ]
    )


def exercise_needs_review(
    env: WebEnv, client: HttpClient, campaign_id: CampaignId
) -> None:
    advance_to(env, client, 17, 30)
    crash_and_recover(env)
    home = client.request("GET", "/")
    assert "Needs review" in home.body
    review_id = needs_review_recipient(env, campaign_id)
    location = post_action(client, f"/needs-review/{review_id}", {"resolution": "sent"})
    assert location == "/?notice=resolved_sent"

    advance_to(env, client, 17, 45)
    crash_and_recover(env)
    review_id = needs_review_recipient(env, campaign_id)
    location = post_action(
        client, f"/needs-review/{review_id}", {"resolution": "again"}
    )
    assert location == "/?notice=resolved_again"
    advance_to(env, client, 17, 59)
    tick(env.sending)
    counts = env.campaigns.recipients.count_by_status(campaign_id)
    assert counts.get(RecipientStatus.NEEDS_REVIEW, 0) == 0


def exercise_unsubscribe_and_cancel(
    env: WebEnv, client: HttpClient, campaign_id: CampaignId
) -> None:
    token = make_unsubscribe_token(
        EmailAddress("bob@example.com"),
        campaign_id,
        env.settings.unsubscribe_secret.encode(),
    )
    done = client.request("POST", f"/unsubscribe/{token}", {})
    assert done.status == HTTP_OK
    suppression = client.request("GET", "/suppression")
    assert "bob@example.com" in suppression.body
    exported = client.request("GET", "/suppression.csv")
    assert "bob@example.com,unsubscribed" in exported.body
    assert "carol@example.com,manual" in exported.body

    upload(client, "second.csv", SECOND_CSV)
    draft = current_draft(env.campaigns)
    assert draft is not None
    second_id = draft.id
    schedule(client, second_id)
    cancel_page = client.request("GET", f"/campaigns/{int(second_id)}/cancel")
    assert cancel_page.status == HTTP_OK
    cancelled = client.request(
        "POST",
        f"/campaigns/{int(second_id)}/cancel",
        {"csrf_token": csrf_token(cancel_page.body)},
    )
    assert cancelled.status == HTTP_REDIRECT
    assert cancelled.headers.get("Location") == "/?notice=cancelled"
    campaign = env.campaigns.campaigns.get(second_id)
    assert campaign is not None
    assert campaign.status is CampaignStatus.CANCELLED
    second_counts = env.campaigns.recipients.count_by_status(second_id)
    assert second_counts.get(RecipientStatus.CANCELLED, 0) == SECOND_CSV_RECIPIENTS


def test_new_upload_cancels_previous_draft_over_http(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            assert login(client, env).status == HTTP_REDIRECT
            upload(client, "first.csv", SECOND_CSV)
            first_draft = current_draft(env.campaigns)
            assert first_draft is not None
            first_id = first_draft.id
            upload(client, "second.csv", SECOND_CSV)
            second_draft = current_draft(env.campaigns)
            assert second_draft is not None
            second_id = second_draft.id
            assert first_id != second_id
            first = env.campaigns.campaigns.get(first_id)
            assert first is not None
            assert first.status is CampaignStatus.CANCELLED
            counts = env.campaigns.recipients.count_by_status(first_id)
            assert counts.get(RecipientStatus.CANCELLED, 0) == SECOND_CSV_RECIPIENTS
    finally:
        env.database.close()


def test_step2_without_a_list_redirects_to_step1(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            assert login(client, env).status == HTTP_REDIRECT
            step2 = client.request("GET", "/step2")
            assert step2.status == HTTP_REDIRECT
            assert step2.headers.get("Location") == "/step1?notice=need_list"
            status = client.request("GET", "/status")
            assert status.status == HTTP_OK
            assert "Sender verified" in status.body
            assert "No backup yet" in status.body
    finally:
        env.database.close()
