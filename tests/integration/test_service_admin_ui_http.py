import dataclasses
from pathlib import Path

from tests.fakes.http_client import HttpClient, RunningServer, csrf_token
from tests.fakes.service_env import (
    ADMIN_TOKEN,
    JsonClient,
    ServiceEnv,
    bearer,
    issue_activation_notice,
    make_service_env,
    running_client,
    sign_checklist,
)
from tests.integration.test_service_http import (
    signup_and_verify_email,
    upload_all_documents,
)

from service.application import review as service_review
from service.config import ServiceConfigurationError, settings_from_mapping
from service.domain.activation import ChecklistItem
from service.domain.records import AccountId
from service.infra.adapters import FakeDomainIntel
from service.web.app import create_app

HTTP_200 = 200
HTTP_201 = 201
HTTP_303 = 303
HTTP_401 = 401
HTTP_403 = 403
HTTP_503 = 503


def ui_login(client: HttpClient, token: str = ADMIN_TOKEN) -> int:
    page = client.request("GET", "/admin")
    assert page.status == HTTP_200, page.body
    response = client.request(
        "POST",
        "/admin/ui/login",
        {"admin_token": token, "csrf_token": csrf_token(page.body)},
    )
    return response.status


def grey_zone_account(client: JsonClient, env: ServiceEnv) -> dict[str, object]:
    account = signup_and_verify_email(
        client, env, "asha@gmail.com", "newshop.example.com"
    )
    decided = client.request(
        "POST",
        f"/accounts/{account['account_id']}/evaluate",
        {},
        bearer(account["account_token"]),
    )
    assert decided.body["status"] == "pending_review", decided.body
    return account


def test_admin_ui_requires_login_and_rejects_wrong_token(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    try:
        with running_client(env) as http:
            client = HttpClient(http.base_url)
            for path in ("/admin/ui/accounts", "/admin/ui/review", "/admin/ui/audit"):
                denied = client.request("GET", path)
                assert denied.status == HTTP_303
                assert denied.headers.get("Location") == "/admin"
            page = client.request("GET", "/admin")
            assert "Admin sign in" in page.body
            assert "Test mode" in page.body
            assert ui_login(client, "wrong-token-that-is-long-enough") == HTTP_401
            assert client.request("GET", "/admin/ui/accounts").status == HTTP_303
            assert ui_login(client) == HTTP_303
            dashboard = client.request("GET", "/admin")
            assert dashboard.status == HTTP_200
            assert "Admin dashboard" in dashboard.body
            assert "Test mode" in dashboard.body
            assert "fake" in dashboard.body
    finally:
        env.database.close()


def test_admin_ui_disabled_when_no_token_configured(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    config = dataclasses.replace(env.deps.config, admin_token_hash="")
    deps = dataclasses.replace(env.deps, config=config)
    try:
        with RunningServer(create_app(deps)) as http:
            client = HttpClient(http.base_url)
            page = client.request("GET", "/admin")
            assert page.status == HTTP_503
            assert "Admin is disabled" in page.body
            api = JsonClient(http.base_url)
            login = api.request("POST", "/admin/login", {"admin_token": ADMIN_TOKEN})
            assert login.status == HTTP_503
    finally:
        env.database.close()


def test_admin_ui_login_and_actions_require_csrf(tmp_path: Path) -> None:
    env = make_service_env(tmp_path, FakeDomainIntel(age_days=10, website_live=False))
    try:
        with running_client(env) as http:
            client = HttpClient(http.base_url)
            no_csrf = client.request(
                "POST", "/admin/ui/login", {"admin_token": ADMIN_TOKEN}
            )
            assert no_csrf.status == HTTP_403
            account = grey_zone_account(JsonClient(http.base_url), env)
            assert ui_login(client) == HTTP_303
            action = client.request(
                "POST",
                f"/admin/ui/accounts/{account['account_id']}/review",
                {"decision": "reject", "note": "no csrf"},
            )
            assert action.status == HTTP_403
            stored = env.deps.accounts.get(AccountId(int(str(account["account_id"]))))
            assert stored is not None and stored.status.value == "pending_review"
    finally:
        env.database.close()


def test_review_queue_approve_flow_and_audit(tmp_path: Path) -> None:
    env = make_service_env(tmp_path, FakeDomainIntel(age_days=10, website_live=False))
    try:
        with running_client(env) as http:
            json_client = JsonClient(http.base_url)
            account = grey_zone_account(json_client, env)
            account_id = account["account_id"]
            client = HttpClient(http.base_url)
            assert ui_login(client) == HTTP_303
            queue = client.request("GET", "/admin/ui/review")
            assert queue.status == HTTP_200
            assert "asha@gmail.com" in queue.body
            assert "government_id" in queue.body
            early = client.request(
                "POST",
                f"/admin/ui/accounts/{account_id}/review",
                {
                    "decision": "approve",
                    "note": "checked",
                    "csrf_token": csrf_token(queue.body),
                },
            )
            assert early.status == HTTP_303
            assert "error=" in (early.headers.get("Location") or "")
            upload_all_documents(json_client, account)
            proof = account["domain_proof"]
            assert isinstance(proof, dict)
            env.dns.add(str(proof["txt_name"]), str(proof["txt_value"]))
            proved = json_client.request(
                "POST",
                f"/accounts/{account_id}/verify-domain",
                {},
                bearer(account["account_token"]),
            )
            assert proved.body["status"] == "pending_review", proved.body
            queue = client.request("GET", "/admin/ui/review")
            assert "government_id.pdf" in queue.body
            no_note = client.request(
                "POST",
                f"/admin/ui/accounts/{account_id}/review",
                {
                    "decision": "approve",
                    "note": "",
                    "csrf_token": csrf_token(queue.body),
                },
            )
            assert "error=" in (no_note.headers.get("Location") or "")
            activation_page = client.request(
                "GET", f"/admin/ui/accounts/{account_id}/activation"
            )
            assert activation_page.status == HTTP_200
            assert "Pending" in activation_page.body
            assert "Verification checklist" in activation_page.body
            checklist_form = {"csrf_token": csrf_token(activation_page.body)}
            for item in ChecklistItem:
                checklist_form[f"sign_{item.value}"] = "1"
                checklist_form[f"evidence_{item.value}"] = f"checked {item.value}"
            signed = client.request(
                "POST", f"/admin/ui/accounts/{account_id}/checklist", checklist_form
            )
            assert signed.status == HTTP_303, signed.body
            queue = client.request("GET", "/admin/ui/review")
            approved = client.request(
                "POST",
                f"/admin/ui/accounts/{account_id}/review",
                {
                    "decision": "approve",
                    "note": "documents checked",
                    "csrf_token": csrf_token(queue.body),
                },
            )
            assert approved.status == HTTP_303
            accounts = client.request("GET", "/admin/ui/accounts")
            assert "approved" in accounts.body
            assert "Activation Notice not issued yet" in accounts.body
            assert "Approved" in accounts.body
            audit = client.request("GET", "/admin/ui/audit")
            assert "review_approved" in audit.body
            assert "documents checked" in audit.body
    finally:
        env.database.close()


def test_suspend_reactivate_logout_and_escaping(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    try:
        with running_client(env) as http:
            json_client = JsonClient(http.base_url)
            account = signup_and_verify_email(
                json_client, env, "asha@acme.example.com", "acme.example.com"
            )
            account_id = account["account_id"]
            proof = account["domain_proof"]
            assert isinstance(proof, dict)
            env.dns.add(str(proof["txt_name"]), str(proof["txt_value"]))
            json_client.request(
                "POST",
                f"/accounts/{account_id}/verify-domain",
                {},
                bearer(account["account_token"]),
            )
            upload_all_documents(json_client, account)
            sign_checklist(env, int(str(account_id)))
            decided = service_review.decide_review(
                env.deps, AccountId(int(str(account_id))), True, "checked"
            )
            assert decided is not None
            issue_activation_notice(env, int(str(account_id)))
            json_client.request(
                "POST",
                f"/accounts/{account_id}/license",
                {},
                bearer(account["account_token"]),
            )
            client = HttpClient(http.base_url)
            assert ui_login(client) == HTTP_303
            accounts = client.request("GET", "/admin/ui/accounts")
            assert "Licensed until" in accounts.body
            suspended = client.request(
                "POST",
                f"/admin/ui/accounts/{account_id}/suspend",
                {"note": "owner test", "csrf_token": csrf_token(accounts.body)},
            )
            assert suspended.status == HTTP_303
            accounts = client.request("GET", "/admin/ui/accounts")
            assert "suspended" in accounts.body
            reinstated = client.request(
                "POST",
                f"/admin/ui/accounts/{account_id}/reinstate",
                {"csrf_token": csrf_token(accounts.body)},
            )
            assert reinstated.status == HTTP_303
            audit = client.request("GET", "/admin/ui/audit")
            assert "account_suspended" in audit.body
            assert "account_reinstated" in audit.body
            dashboard = client.request("GET", "/admin")
            logout = client.request(
                "POST", "/admin/ui/logout", {"csrf_token": csrf_token(dashboard.body)}
            )
            assert logout.status == HTTP_303
            assert client.request("GET", "/admin/ui/accounts").status == HTTP_303
    finally:
        env.database.close()


def test_account_fields_are_escaped_in_admin_pages(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    try:
        with running_client(env) as http:
            json_client = JsonClient(http.base_url)
            created = json_client.request(
                "POST",
                "/accounts",
                {
                    "name": "Asha",
                    "business_name": "<script>alert(1)</script>",
                    "business_email": "asha@acme.example.com",
                    "sending_domain": "acme.example.com",
                    "intended_use": "Send invoices",
                },
            )
            assert created.status == HTTP_201, created.body
            client = HttpClient(http.base_url)
            assert ui_login(client) == HTTP_303
            accounts = client.request("GET", "/admin/ui/accounts")
            assert "<script>alert(1)</script>" not in accounts.body
            assert "&lt;script&gt;" in accounts.body
    finally:
        env.database.close()


def test_cookie_secure_false_refused_off_loopback() -> None:
    values = {
        "SERVICE_APP_SECRET": "s" * 40,
        "SERVICE_ADMIN_TOKEN": "unit-test-operator-value-0123456789",
        "SERVICE_OTP_PROVIDER": "resend",
        "SERVICE_OTP_API_KEY": "key",
        "SERVICE_OTP_FROM_ADDRESS": "codes@acme.example.com",
        "SERVICE_HOST": "0.0.0.0",
        "SERVICE_COOKIE_SECURE": "false",
    }
    try:
        settings_from_mapping(values)
    except ServiceConfigurationError as error:
        assert "SERVICE_COOKIE_SECURE" in str(error)
    else:
        raise AssertionError("expected configuration error")
    local = settings_from_mapping(
        {**values, "SERVICE_HOST": "127.0.0.1", "SERVICE_OTP_PROVIDER": "dev"}
    )
    assert local.config.cookie_secure is False
    assert local.config.otp_provider == "dev"
