import base64
from datetime import timedelta
from pathlib import Path

from tests.fakes.service_env import (
    ADMIN_TOKEN,
    JsonClient,
    ServiceEnv,
    bearer,
    make_service_env,
    running_client,
)

from service.domain.activation import ChecklistItem
from service.domain.records import AccountId
from service.infra.adapters import FakeDomainIntel

HTTP_200 = 200
HTTP_201 = 201
HTTP_401 = 401
HTTP_403 = 403
HTTP_409 = 409
HTTP_422 = 422
HTTP_429 = 429


def signup_payload(
    email: str, domain: str, business: str = "Acme Traders"
) -> dict[str, object]:
    return {
        "name": "Asha Rao",
        "business_name": business,
        "business_email": email,
        "sending_domain": domain,
        "intended_use": "Send invoices to our customers",
    }


def signup_and_verify_email(
    client: JsonClient, env: ServiceEnv, email: str, domain: str
) -> dict[str, object]:
    created = client.request("POST", "/accounts", signup_payload(email, domain))
    assert created.status == HTTP_201, created.body
    assert created.body["status"] == "pending_email"
    account_id = created.body["account_id"]
    code = env.mailer.sent[-1].code
    verified = client.request(
        "POST", f"/accounts/{account_id}/verify-email", {"code": code}
    )
    assert verified.status == HTTP_200, verified.body
    assert verified.body["email_verified"] is True
    return verified.body


def test_signup_otp_domain_proof_checklist_notice_and_license(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    with running_client(env) as http:
        client = JsonClient(http.base_url)
        account = signup_and_verify_email(
            client, env, "asha@acme.example.com", "acme.example.com"
        )
        account_id = account["account_id"]
        proof = account["domain_proof"]
        assert isinstance(proof, dict)
        env.dns.add(str(proof["txt_name"]), str(proof["txt_value"]))
        denied = client.request(
            "POST",
            f"/accounts/{account_id}/license",
            {},
            bearer(account["account_token"]),
        )
        assert denied.status == HTTP_403
        decided = client.request(
            "POST",
            f"/accounts/{account_id}/verify-domain",
            {},
            bearer(account["account_token"]),
        )
        assert decided.status == HTTP_200, decided.body
        assert decided.body["status"] == "pending_review"
        risk = decided.body["risk"]
        assert isinstance(risk, dict) and risk["outcome"] == "auto_approve"
        upload_all_documents(client, account)
        headers = admin_session(client)
        sign_checklist_http(client, headers, account_id)
        approved = client.request(
            "POST",
            f"/admin/accounts/{account_id}/review",
            {"decision": "approve", "note": "checklist checked"},
            headers,
        )
        assert approved.status == HTTP_200, approved.body
        assert approved.body["activation_status"] == "Approved"
        denied_notice = client.request(
            "POST",
            f"/accounts/{account_id}/license",
            {},
            bearer(account["account_token"]),
        )
        assert denied_notice.status == HTTP_403
        assert denied_notice.body["error"] == "activation_notice_pending"
        issue_notice_http(client, headers, account_id)
        license_response = client.request(
            "POST",
            f"/accounts/{account_id}/license",
            {},
            bearer(account["account_token"]),
        )
        assert license_response.status == HTTP_200, license_response.body
        token = license_response.body["license_token"]
        checked = client.request("POST", "/license/verify", {"license_token": token})
        assert checked.status == HTTP_200 and checked.body["valid"] is True
        refreshed = client.request(
            "POST",
            f"/accounts/{account_id}/license/refresh",
            {"license_token": token},
            bearer(account["account_token"]),
        )
        assert refreshed.status == HTTP_200, refreshed.body
    actions = [
        event.action
        for event in env.deps.audit.list_for_account(AccountId(int(str(account_id))))
    ]
    assert "signup" in actions
    assert "risk_auto_approve" in actions
    assert "license_issued" in actions
    env.database.close()


def admin_session(client: JsonClient) -> dict[str, str]:
    login = client.request("POST", "/admin/login", {"admin_token": ADMIN_TOKEN})
    assert login.status == HTTP_200, login.body
    cookie = login.headers.get("set-cookie", "").split(";")[0]
    return {"Cookie": cookie, "X-CSRF-Token": str(login.body["csrf_token"])}


def sign_checklist_http(
    client: JsonClient, headers: dict[str, str], account_id: object
) -> None:
    response = client.request(
        "POST",
        f"/admin/accounts/{account_id}/checklist",
        {"evidence": {item.value: f"checked {item.value}" for item in ChecklistItem}},
        headers,
    )
    assert response.status == HTTP_200, response.body
    checklist = response.body["checklist"]
    assert isinstance(checklist, dict) and checklist["complete"] is True


def issue_notice_http(
    client: JsonClient, headers: dict[str, str], account_id: object
) -> None:
    response = client.request(
        "POST",
        f"/admin/accounts/{account_id}/activation-notice",
        {"reference": "test-activation-notice"},
        headers,
    )
    assert response.status == HTTP_200, response.body
    notice = response.body["activation_notice"]
    assert isinstance(notice, dict)
    assert notice["reference"] == "test-activation-notice"


def upload_all_documents(client: JsonClient, account: dict[str, object]) -> None:
    account_id = account["account_id"]
    for kind in (
        "government_id",
        "business_registration",
        "authorisation_proof",
    ):
        content = base64.b64encode(
            b"%PDF-1.4\n" + f"document-{kind} ".encode() * 8
        ).decode()
        response = client.request(
            "POST",
            f"/accounts/{account_id}/documents",
            {
                "kind": kind,
                "filename": f"{kind}.pdf",
                "content_type": "application/pdf",
                "content_base64": content,
            },
            bearer(account["account_token"]),
        )
        assert response.status == HTTP_201, response.body


def test_grey_zone_document_review_then_approve(tmp_path: Path) -> None:
    env = make_service_env(tmp_path, FakeDomainIntel(age_days=10, website_live=False))
    with running_client(env) as http:
        client = JsonClient(http.base_url)
        account = signup_and_verify_email(
            client, env, "asha@gmail.com", "newshop.example.com"
        )
        account_id = account["account_id"]
        decided = client.request(
            "POST",
            f"/accounts/{account_id}/evaluate",
            {},
            bearer(account["account_token"]),
        )
        assert decided.status == HTTP_200, decided.body
        assert decided.body["status"] == "pending_review"
        headers = admin_session(client)
        queue = client.request("GET", "/admin/review-queue", None, headers)
        assert queue.status == HTTP_200
        early = client.request(
            "POST",
            f"/admin/accounts/{account_id}/review",
            {"decision": "approve", "note": "checked"},
            headers,
        )
        assert early.status == HTTP_422
        assert early.body["error"] == "verification_incomplete"
        upload_all_documents(client, account)
        proof = account["domain_proof"]
        assert isinstance(proof, dict)
        env.dns.add(str(proof["txt_name"]), str(proof["txt_value"]))
        proved = client.request(
            "POST",
            f"/accounts/{account_id}/verify-domain",
            {},
            bearer(account["account_token"]),
        )
        assert proved.body["status"] == "pending_review", proved.body
        sign_checklist_http(client, headers, account_id)
        approved = client.request(
            "POST",
            f"/admin/accounts/{account_id}/review",
            {"decision": "approve", "note": "documents checked"},
            headers,
        )
        assert approved.status == HTTP_200, approved.body
        assert approved.body["status"] == "approved"
        assert approved.body["activation_status"] == "Approved"
        issue_notice_http(client, headers, account_id)
        license_response = client.request(
            "POST",
            f"/accounts/{account_id}/license",
            {},
            bearer(account["account_token"]),
        )
        assert license_response.status == HTTP_200
    env.database.close()


def test_original_client_gets_no_shortcut(tmp_path: Path) -> None:
    env = make_service_env(tmp_path, FakeDomainIntel(age_days=10, website_live=False))
    with running_client(env) as http:
        client = JsonClient(http.base_url)
        account = signup_and_verify_email(
            client, env, "owner@original-client.example.com", "claims.example.com"
        )
        account_id = account["account_id"]
        license_response = client.request(
            "POST",
            f"/accounts/{account_id}/license",
            {},
            bearer(account["account_token"]),
        )
        assert license_response.status == HTTP_403
        decided = client.request(
            "POST",
            f"/accounts/{account_id}/evaluate",
            {},
            bearer(account["account_token"]),
        )
        assert decided.body["status"] == "pending_review"
    env.database.close()


def test_suspension_stops_refresh_and_token_expires_within_48h(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    with running_client(env) as http:
        client = JsonClient(http.base_url)
        account = signup_and_verify_email(
            client, env, "asha@acme.example.com", "acme.example.com"
        )
        account_id = account["account_id"]
        proof = account["domain_proof"]
        assert isinstance(proof, dict)
        env.dns.add(str(proof["txt_name"]), str(proof["txt_value"]))
        client.request(
            "POST",
            f"/accounts/{account_id}/verify-domain",
            {},
            bearer(account["account_token"]),
        )
        upload_all_documents(client, account)
        headers = admin_session(client)
        sign_checklist_http(client, headers, account_id)
        client.request(
            "POST",
            f"/admin/accounts/{account_id}/review",
            {"decision": "approve", "note": "checklist checked"},
            headers,
        )
        issue_notice_http(client, headers, account_id)
        issued = client.request(
            "POST",
            f"/accounts/{account_id}/license",
            {},
            bearer(account["account_token"]),
        )
        token = issued.body["license_token"]
        suspended = client.request(
            "POST",
            f"/admin/accounts/{account_id}/suspend",
            {"note": "abuse report"},
            headers,
        )
        assert suspended.body["status"] == "suspended"
        refresh = client.request(
            "POST",
            f"/accounts/{account_id}/license/refresh",
            {"license_token": token},
            bearer(account["account_token"]),
        )
        assert refresh.status in (401, 403)
        env.clock.value = env.clock.value + timedelta(hours=48)
        checked = client.request("POST", "/license/verify", {"license_token": token})
        assert checked.status == HTTP_401
    env.database.close()


def wrong_code(code: str) -> str:
    return "000000" if code != "000000" else "111111"


def test_login_verify_with_email_and_code_only(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    with running_client(env) as http:
        client = JsonClient(http.base_url)
        signup_and_verify_email(
            client, env, "asha@acme.example.com", "acme.example.com"
        )
        sent = client.request(
            "POST", "/accounts/login/request", {"email": "asha@acme.example.com"}
        )
        assert sent.status == HTTP_200
        code = env.mailer.sent[-1].code
        wrong = client.request(
            "POST",
            "/accounts/login/verify",
            {"email": "asha@acme.example.com", "code": wrong_code(code)},
        )
        unknown = client.request(
            "POST",
            "/accounts/login/verify",
            {"email": "nobody@acme.example.com", "code": code},
        )
        assert wrong.status == unknown.status
        assert wrong.body == unknown.body
        verified = client.request(
            "POST",
            "/accounts/login/verify",
            {"email": "asha@acme.example.com", "code": code},
        )
        assert verified.status == HTTP_200, verified.body
        assert verified.body["email_verified"] is True
        assert verified.body["account_token"]
    env.database.close()
