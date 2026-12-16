from pathlib import Path

from tests.fakes.http_client import HttpClient, RunningServer, csrf_token, login
from tests.fakes.web_env import make_web_env

from mailer.domain.records import CampaignStatus

HTTP_OK = 200
HTTP_REDIRECT = 303
CSV_TEXT = (
    "email,first_name,last_name,company,list_type\n"
    "jane@example.com,Jane,Doe,Acme,cold\n"
)


def post_template(client: HttpClient, subject: str, body: str) -> tuple[int, str]:
    page = client.request("GET", "/step1")
    response = client.request(
        "POST",
        "/template",
        {"subject": subject, "body": body, "csrf_token": csrf_token(page.body)},
    )
    return response.status, response.body


def test_template_save_blocks_impersonation_over_http(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    with RunningServer(env.app) as client:
        login(client, env)
        status, body = post_template(
            client, "Your SBI account is blocked", "Verify your OTP now."
        )
        assert status == HTTP_OK
        assert "was not saved" in body
        assert "State Bank of India" in body
        assert "impersonates" in body

        status, _body = post_template(
            client,
            "Amazon rainforest tour photos",
            "We trekked the Amazon basin last week.",
        )
        assert status == HTTP_REDIRECT

    actions = [entry.action for entry in env.campaigns.audit.recent(20)]
    assert "impersonation_blocked" in actions


def test_schedule_blocks_impersonating_snapshot_over_http(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    env.campaigns.template.save(
        "Income Tax refund notice",
        "Verify your bank details to claim it.",
        env.clock.now(),
    )
    with RunningServer(env.app) as client:
        login(client, env)
        page = client.request("GET", "/step1")
        report = client.upload(
            "/upload", "list.csv", CSV_TEXT.encode(), csrf_token(page.body)
        )
        assert report.status == HTTP_OK
        campaign_id = str(int(env.campaigns.campaigns.list_recent(5)[0].id))

        step2 = client.request("GET", "/step2")
        confirm = client.request(
            "POST",
            "/schedule/confirm",
            {"campaign_id": campaign_id, "csrf_token": csrf_token(step2.body)},
        )
        done = client.request(
            "POST",
            "/schedule",
            {"campaign_id": campaign_id, "csrf_token": csrf_token(confirm.body)},
        )
        assert done.status == HTTP_OK
        assert "was not scheduled" in done.body
        assert "Income Tax Department" in done.body
        assert "Nothing was queued" in done.body

    draft = env.campaigns.campaigns.list_recent(5)[0]
    assert draft.status is CampaignStatus.DRAFT
    actions = [entry.action for entry in env.campaigns.audit.recent(20)]
    assert "impersonation_blocked" in actions
    assert "campaign_scheduled" not in actions
