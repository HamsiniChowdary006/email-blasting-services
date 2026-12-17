from dataclasses import replace
from pathlib import Path

from tests.fakes.service_env import JsonClient, make_service_env, running_client

from service.infra.otp_mail import DevOtpMailer

HTTP_200 = 200
HTTP_201 = 201


def signup_payload() -> dict[str, object]:
    return {
        "name": "Asha Rao",
        "business_name": "Acme Traders",
        "business_email": "asha@acme.example.com",
        "sending_domain": "acme.example.com",
        "intended_use": "Send invoices to our customers",
    }


def test_dev_provider_surfaces_code_in_signup_and_login_responses(
    tmp_path: Path,
) -> None:
    env = make_service_env(tmp_path)
    env.deps = replace(env.deps, mailer=DevOtpMailer(expiry_minutes=10))
    with running_client(env) as http:
        client = JsonClient(http.base_url)
        created = client.request("POST", "/accounts", signup_payload())
        assert created.status == HTTP_201, created.body
        assert created.body["dev_code"] == "123456"
        verified = client.request(
            "POST",
            f"/accounts/{created.body['account_id']}/verify-email",
            {"code": created.body["dev_code"]},
        )
        assert verified.status == HTTP_200, verified.body
        assert "dev_code" not in verified.body
        login = client.request(
            "POST", "/accounts/login/request", {"email": "asha@acme.example.com"}
        )
        assert login.status == HTTP_200, login.body
        assert login.body["dev_code"] == "123456"
        unknown = client.request(
            "POST", "/accounts/login/request", {"email": "nobody@acme.example.com"}
        )
        assert unknown.status == HTTP_200, unknown.body
        assert "dev_code" not in unknown.body


def test_fake_provider_never_surfaces_code_in_responses(tmp_path: Path) -> None:
    env = make_service_env(tmp_path)
    with running_client(env) as http:
        client = JsonClient(http.base_url)
        created = client.request("POST", "/accounts", signup_payload())
        assert created.status == HTTP_201, created.body
        assert "dev_code" not in created.body
        login = client.request(
            "POST", "/accounts/login/request", {"email": "asha@acme.example.com"}
        )
        assert login.status == HTTP_200, login.body
        assert "dev_code" not in login.body
