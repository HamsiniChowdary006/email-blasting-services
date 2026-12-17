from pathlib import Path

from tests.fakes.service_env import (
    ADMIN_TOKEN,
    JsonClient,
    bearer,
    make_service_env,
    running_client,
)
from tests.integration.test_service_http import (
    admin_session,
    signup_and_verify_email,
    signup_payload,
)

HTTP_200 = 200
HTTP_201 = 201
HTTP_401 = 401
HTTP_403 = 403
HTTP_409 = 409
HTTP_422 = 422
HTTP_429 = 429


def test_service_rejects_recipients_templates_and_ses_credentials(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    with running_client(env) as http:
        client = JsonClient(http.base_url)
        for field in ("recipients", "template", "aws_secret_access_key"):
            payload = signup_payload("a@acme.example.com", "acme.example.com")
            payload[field] = "x"
            response = client.request("POST", "/accounts", payload)
            assert response.status == HTTP_422, response.body
            assert response.body["error"] == "forbidden_field"
        payload = signup_payload("a@acme.example.com", "acme.example.com")
        payload["surprise"] = "x"
        response = client.request("POST", "/accounts", payload)
        assert response.status == HTTP_422
        assert response.body["error"] == "unknown_field"
    env.database.close()


def test_disposable_and_impersonation_auto_reject(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    with running_client(env) as http:
        client = JsonClient(http.base_url)
        account = signup_and_verify_email(
            client, env, "a@mailinator.com", "acme.example.com"
        )
        decided = client.request(
            "POST",
            f"/accounts/{account['account_id']}/evaluate",
            {},
            bearer(account["account_token"]),
        )
        assert decided.body["status"] == "rejected"
        created = client.request(
            "POST",
            "/accounts",
            signup_payload("b@evil.example.com", "evil.example.com", "SBI Cards"),
        )
        assert created.status == HTTP_201
        account_id = created.body["account_id"]
        verified = client.request(
            "POST",
            f"/accounts/{account_id}/verify-email",
            {"code": env.mailer.sent[-1].code},
        )
        decided = client.request(
            "POST",
            f"/accounts/{account_id}/evaluate",
            {},
            bearer(verified.body["account_token"]),
        )
        assert decided.body["status"] == "rejected"
    env.database.close()


def test_one_account_per_verified_domain_and_wrong_otp(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    with running_client(env) as http:
        client = JsonClient(http.base_url)
        first = signup_and_verify_email(
            client, env, "a@acme.example.com", "acme.example.com"
        )
        proof = first["domain_proof"]
        assert isinstance(proof, dict)
        env.dns.add(str(proof["txt_name"]), str(proof["txt_value"]))
        client.request(
            "POST",
            f"/accounts/{first['account_id']}/verify-domain",
            {},
            bearer(first["account_token"]),
        )
        second = signup_and_verify_email(
            client, env, "b@acme.example.com", "acme.example.com"
        )
        conflict = client.request(
            "POST",
            f"/accounts/{second['account_id']}/verify-domain",
            {},
            bearer(second["account_token"]),
        )
        assert conflict.status == HTTP_409
        created = client.request(
            "POST",
            "/accounts",
            signup_payload("c@other.example.com", "other.example.com"),
        )
        wrong = client.request(
            "POST",
            f"/accounts/{created.body['account_id']}/verify-email",
            {"code": "999999"},
        )
        assert wrong.status == HTTP_422
    env.database.close()


def test_admin_requires_auth_and_csrf(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    with running_client(env) as http:
        client = JsonClient(http.base_url)
        assert client.request("GET", "/admin/review-queue").status == HTTP_401
        bad = client.request("POST", "/admin/login", {"admin_token": "wrong"})
        assert bad.status == HTTP_401
        headers = admin_session(client)
        no_csrf = {"Cookie": headers["Cookie"]}
        response = client.request(
            "POST", "/admin/accounts/1/suspend", {"note": "x"}, no_csrf
        )
        assert response.status == HTTP_403
        assert ADMIN_TOKEN not in str(response.body)
    env.database.close()


def test_signup_rate_limit(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    with running_client(env) as http:
        client = JsonClient(http.base_url)
        statuses = []
        for index in range(12):
            response = client.request(
                "POST",
                "/accounts",
                signup_payload(
                    f"user{index}@shop{index}.example.com",
                    f"shop{index}.example.com",
                ),
            )
            statuses.append(response.status)
        assert HTTP_429 in statuses
    env.database.close()
