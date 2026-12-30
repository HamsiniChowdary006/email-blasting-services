import base64
from pathlib import Path

from tests.fakes.http_client import HttpClient
from tests.fakes.sending import START, SendingEnvOptions, make_sending_env
from tests.fakes.service_env import (
    JsonClient,
    ServiceEnv,
    bearer,
    make_service_env,
    running_client,
)
from tests.integration.test_service_admin_ui_http import ui_login
from tests.integration.test_service_http import (
    admin_session,
    sign_checklist_http,
    signup_and_verify_email,
    upload_all_documents,
)

from mailer.application.sending import tick
from mailer.domain.records import CampaignStatus, ListType, NewCampaign, NewRecipient
from mailer.domain.values import EmailAddress
from service.domain.records import AccountId
from service.infra.adapters import FakeDomainIntel

HTTP_200 = 200
HTTP_201 = 201
HTTP_303 = 303
HTTP_401 = 401
HTTP_409 = 409
HTTP_422 = 422
HTTP_429 = 429
PDF_BYTES = b"%PDF-1.4\n" + b"review-document-content " * 8


def grey_account(
    client: JsonClient, env: ServiceEnv, email: str = "asha@gmail.com"
) -> dict[str, object]:
    account = signup_and_verify_email(client, env, email, "newshop.example.com")
    decided = client.request(
        "POST",
        f"/accounts/{account['account_id']}/evaluate",
        {},
        bearer(account["account_token"]),
    )
    assert decided.body["status"] == "pending_review", decided.body
    return account


def prove_domain(
    client: JsonClient, env: ServiceEnv, account: dict[str, object]
) -> None:
    proof = account["domain_proof"]
    assert isinstance(proof, dict)
    env.dns.add(str(proof["txt_name"]), str(proof["txt_value"]))
    checked = client.request(
        "POST",
        f"/accounts/{account['account_id']}/verify-domain",
        {},
        bearer(account["account_token"]),
    )
    assert checked.status == HTTP_200, checked.body
    assert checked.body["domain_verified"] is True
    assert checked.body["status"] == "pending_review"


def test_junk_documents_are_rejected_at_upload(tmp_path: Path) -> None:
    env = make_service_env(tmp_path, FakeDomainIntel(age_days=10, website_live=False))
    try:
        with running_client(env) as http:
            client = JsonClient(http.base_url)
            account = grey_account(client, env)
            for content, content_type in (
                (b"x", "application/pdf"),
                (
                    b"not a pdf at all, just text pretending to be one......",
                    "application/pdf",
                ),
                (PDF_BYTES, "image/png"),
                (b"<html><script>alert(1)</script></html>" + b" " * 40, "text/plain"),
            ):
                response = client.request(
                    "POST",
                    f"/accounts/{account['account_id']}/documents",
                    {
                        "kind": "government_id",
                        "filename": "id.pdf",
                        "content_type": content_type,
                        "content_base64": base64.b64encode(content).decode(),
                    },
                    bearer(account["account_token"]),
                )
                assert response.status == HTTP_422, response.body
    finally:
        env.database.close()


def test_admin_cannot_approve_without_domain_proof(tmp_path: Path) -> None:
    env = make_service_env(tmp_path, FakeDomainIntel(age_days=10, website_live=False))
    try:
        with running_client(env) as http:
            client = JsonClient(http.base_url)
            account = grey_account(client, env)
            upload_all_documents(client, account)
            headers = admin_session(client)
            denied = client.request(
                "POST",
                f"/admin/accounts/{account['account_id']}/review",
                {"decision": "approve", "note": "looks fine"},
                headers,
            )
            assert denied.status == HTTP_422, denied.body
            assert denied.body["error"] == "verification_incomplete"
            prove_domain(client, env, account)
            sign_checklist_http(client, headers, account["account_id"])
            approved = client.request(
                "POST",
                f"/admin/accounts/{account['account_id']}/review",
                {"decision": "approve", "note": "documents and domain checked"},
                headers,
            )
            assert approved.status == HTTP_200, approved.body
            assert approved.body["status"] == "approved"
    finally:
        env.database.close()


def test_admin_can_view_document_with_safe_headers_and_audit(tmp_path: Path) -> None:
    env = make_service_env(tmp_path, FakeDomainIntel(age_days=10, website_live=False))
    try:
        with running_client(env) as http:
            client = JsonClient(http.base_url)
            account = grey_account(client, env)
            upload_all_documents(client, account)
            documents = env.deps.documents.list_for_account(
                AccountId(int(str(account["account_id"])))
            )
            document_id = int(documents[0].id)
            path = f"/admin/accounts/{account['account_id']}/documents/{document_id}"
            anon = HttpClient(http.base_url).request("GET", path)
            assert anon.status == HTTP_401
            raw = HttpClient(http.base_url)
            assert ui_login(raw) == HTTP_303
            viewed = raw.request("GET", path)
            assert viewed.status == HTTP_200, viewed.body[:200]
            assert viewed.headers.get("x-content-type-options") == "nosniff"
            assert "sandbox" in (viewed.headers.get("content-security-policy") or "")
            assert "inline" in (viewed.headers.get("content-disposition") or "")
            actions = [
                event.action
                for event in env.deps.audit.list_for_account(
                    AccountId(int(str(account["account_id"])))
                )
            ]
            assert "document_viewed" in actions
            page = raw.request("GET", "/admin/ui/review")
            assert "Email verified" in page.body
            assert "Domain proof" in page.body
            assert f"/documents/{document_id}" in page.body
    finally:
        env.database.close()


def test_pending_review_cannot_re_evaluate_to_auto_approve(tmp_path: Path) -> None:
    env = make_service_env(tmp_path, FakeDomainIntel(age_days=10, website_live=False))
    try:
        with running_client(env) as http:
            client = JsonClient(http.base_url)
            account = grey_account(client, env)
            again = client.request(
                "POST",
                f"/accounts/{account['account_id']}/evaluate",
                {},
                bearer(account["account_token"]),
            )
            assert again.status == HTTP_409, again.body
            stored = env.deps.accounts.get(AccountId(int(str(account["account_id"]))))
            assert stored is not None and stored.status.value == "pending_review"
    finally:
        env.database.close()


def test_rejected_account_cannot_re_evaluate_or_verify_domain(tmp_path: Path) -> None:
    env = make_service_env(tmp_path, FakeDomainIntel(age_days=10, website_live=False))
    try:
        with running_client(env) as http:
            client = JsonClient(http.base_url)
            account = grey_account(client, env)
            headers = admin_session(client)
            rejected = client.request(
                "POST",
                f"/admin/accounts/{account['account_id']}/review",
                {"decision": "reject", "note": "not eligible"},
                headers,
            )
            assert rejected.status == HTTP_200
            for path in ("evaluate", "verify-domain"):
                response = client.request(
                    "POST",
                    f"/accounts/{account['account_id']}/{path}",
                    {},
                    bearer(account["account_token"]),
                )
                assert response.status == HTTP_409, (path, response.body)
    finally:
        env.database.close()


def test_verify_domain_and_evaluate_are_rate_limited(tmp_path: Path) -> None:
    env = make_service_env(tmp_path, FakeDomainIntel(age_days=10, website_live=False))
    try:
        with running_client(env) as http:
            client = JsonClient(http.base_url)
            account = signup_and_verify_email(
                client, env, "asha@gmail.com", "newshop.example.com"
            )
            statuses = []
            for _ in range(12):
                response = client.request(
                    "POST",
                    f"/accounts/{account['account_id']}/verify-domain",
                    {},
                    bearer(account["account_token"]),
                )
                statuses.append(response.status)
            assert HTTP_429 in statuses
    finally:
        env.database.close()


def test_worker_blocks_csv_injected_impersonation_before_sending(
    tmp_path: Path,
) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=10))
    campaign_id = env.campaigns.create(
        NewCampaign(
            "March",
            "march.csv",
            "{{company}} account update",
            "Hi {{first_name}}, verify your account now.",
            env.clock.now(),
        )
    )
    env.recipients.add_many(
        campaign_id,
        (
            NewRecipient(
                EmailAddress("jane@example.com"), ListType.COLD, "Jane", "", "SBI"
            ),
        ),
    )
    rows = env.recipients.list_for_campaign(campaign_id)
    env.recipients.schedule(tuple((row.id, START) for row in rows))
    env.campaigns.set_status(campaign_id, CampaignStatus.SCHEDULED)
    try:
        report = tick(env.deps)
        assert report.sent == 0
        assert len(env.gateway.sent_messages) == 0
        assert env.app_state.get().paused is True
        actions = [entry.action for entry in env.audit.recent(20)]
        assert "impersonation_blocked" in actions
    finally:
        env.database.close()
