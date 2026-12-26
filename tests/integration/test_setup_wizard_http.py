from dataclasses import replace
from pathlib import Path

from tests.fakes.http_client import RunningServer, csrf_token
from tests.fakes.web_env import WebEnvOptions, make_web_env

from mailer.domain.account import AccountStatus

HTTP_OK = 200
HTTP_REDIRECT = 303
HTTP_FORBIDDEN = 403


def signup_form(token: str) -> dict[str, str]:
    return {
        "csrf_token": token,
        "name": "Ada Owner",
        "business_name": "Acme Claims",
        "business_email": "ada@acme.test",
        "sending_domain": "acme.test",
        "intended_use": "Send claim updates to our customers.",
        "terms_accepted": "yes",
    }


def test_first_run_wizard_signup_verify_approve_and_prefill(
    tmp_path: Path,
) -> None:
    env = make_web_env(tmp_path, WebEnvOptions(with_account_service=True))
    with RunningServer(env.app) as client:
        login = client.request("GET", "/login")
        setup = client.request("GET", "/setup")
        assert login.status == HTTP_REDIRECT
        assert login.headers.get("Location") == "/setup"
        assert setup.status == HTTP_OK
        assert "Create an account" in setup.body
        assert 'class="sidebar"' not in setup.body
        assert "example.com" not in setup.body

        no_csrf = client.request("POST", "/setup/signup", {"name": "Ada"})
        assert no_csrf.status == HTTP_FORBIDDEN

        signed_up = client.request(
            "POST", "/setup/signup", signup_form(csrf_token(setup.body))
        )
        assert signed_up.status == HTTP_OK
        assert "Enter the code we emailed you" in signed_up.body
        assert "Your account ID is" in signed_up.body

        verified = client.request(
            "POST",
            "/setup/verify",
            {"csrf_token": csrf_token(signed_up.body), "code": "123456"},
        )
        assert verified.status == HTTP_OK
        assert "approved and licensed" in verified.body
        assert 'class="sidebar"' in verified.body
        assert 'aria-current="page">Account<' in verified.body
        assert verified.cookie_header("mailer_session")

        settings = client.request("GET", "/settings")
        assert settings.status == HTTP_OK
        assert "Acme Claims" in settings.body
        assert "acme.test" in settings.body
        assert "hello@send.acme.test" in settings.body
        assert "ada@acme.test" in settings.body
        assert "sender@send.example.com" not in settings.body

        dashboard = client.request("GET", "/")
        assert dashboard.status == HTTP_OK
        assert "licence has expired" not in dashboard.body
        health = client.request("GET", "/healthz")
        assert '"license":"active"' in health.body
    env.database.close()


def test_grey_zone_wizard_shows_documents_and_uploads(
    tmp_path: Path,
) -> None:
    env = make_web_env(tmp_path, WebEnvOptions(with_account_service=True))
    assert env.account_service is not None
    env.account_service.evaluation_status = AccountStatus.PENDING_REVIEW
    with RunningServer(env.app) as client:
        setup = client.request("GET", "/setup")
        signed_up = client.request(
            "POST", "/setup/signup", signup_form(csrf_token(setup.body))
        )
        verified = client.request(
            "POST",
            "/setup/verify",
            {"csrf_token": csrf_token(signed_up.body), "code": "123456"},
        )
        assert "Verification in progress" in verified.body
        assert "Government ID" in verified.body
        assert "Business registration" in verified.body
        assert "authorised to act" in verified.body
        assert "sample of the email" not in verified.body
        assert "up to 10 MB" in verified.body
        assert "Sending stays off" in verified.body

        uploaded = client.upload_document(
            "/setup/document",
            csrf_token(verified.body),
            ("government_id", "id.pdf", b"%PDF-fake"),
        )
        assert uploaded.status == HTTP_OK
        assert "Document uploaded" in uploaded.body
        assert env.account_service.documents == [("government_id", "id.pdf")]

        dashboard = client.request("GET", "/")
        assert "Verification in progress" in dashboard.body
    env.database.close()


def test_domain_proof_step_is_shown_honestly(tmp_path: Path) -> None:
    env = make_web_env(tmp_path, WebEnvOptions(with_account_service=True))
    assert env.account_service is not None
    env.account_service.domain_proof_ready = False
    with RunningServer(env.app) as client:
        setup = client.request("GET", "/setup")
        signed_up = client.request(
            "POST", "/setup/signup", signup_form(csrf_token(setup.body))
        )
        verified = client.request(
            "POST",
            "/setup/verify",
            {"csrf_token": csrf_token(signed_up.body), "code": "123456"},
        )
        assert "Prove you own your domain" in verified.body
        assert "_claims-mailer.acme.test" in verified.body
        assert "claims-mailer-verify=proof-value" in verified.body
        assert "Your account is approved and licensed" not in verified.body
        assert "Verification checklist" in verified.body
        assert "Email: <strong>Verified</strong>" in verified.body
        assert "Domain proof: <strong>Pending</strong>" in verified.body
        assert "Identity: <strong>After domain proof</strong>" in verified.body
        checked = client.request(
            "POST", "/setup/check", {"csrf_token": csrf_token(verified.body)}
        )
        assert "could not find the DNS TXT record yet" in checked.body
        env.account_service.domain_proof_error_code = "domain_proof_lookup_failed"
        failed = client.request(
            "POST", "/setup/check", {"csrf_token": csrf_token(checked.body)}
        )
        assert "could not look up your DNS record" in failed.body
        env.account_service.domain_proof_ready = True
        env.account_service.evaluation_status = AccountStatus.PENDING_REVIEW
        done = client.request(
            "POST", "/setup/check", {"csrf_token": csrf_token(failed.body)}
        )
        assert "Domain verified" in done.body
        assert "Domain proof: <strong>Verified</strong>" in done.body
        assert "Identity: <strong>Next</strong>" in done.body
    env.database.close()


def test_suspended_account_banner_and_health(tmp_path: Path) -> None:
    env = make_web_env(tmp_path, WebEnvOptions(with_account_service=True))
    assert env.account_service is not None
    with RunningServer(env.app) as client:
        setup = client.request("GET", "/setup")
        signed_up = client.request(
            "POST", "/setup/signup", signup_form(csrf_token(setup.body))
        )
        client.request(
            "POST",
            "/setup/verify",
            {"csrf_token": csrf_token(signed_up.body), "code": "123456"},
        )
        env.account_service.profile = replace(
            env.account_service.profile, status=AccountStatus.SUSPENDED
        )
        checked = client.request(
            "POST", "/setup/check", {"csrf_token": csrf_token(setup.body)}
        )
        assert "account is suspended" in checked.body
        dashboard = client.request("GET", "/")
        assert "account is suspended" in dashboard.body
        health = client.request("GET", "/healthz")
        assert '"license":"suspended"' in health.body
    env.database.close()


def test_unreachable_service_is_plain_language(tmp_path: Path) -> None:
    env = make_web_env(tmp_path, WebEnvOptions(with_account_service=True))
    assert env.account_service is not None
    env.account_service.unreachable = True
    with RunningServer(env.app) as client:
        setup = client.request("GET", "/setup")
        signed_up = client.request(
            "POST", "/setup/signup", signup_form(csrf_token(setup.body))
        )
        assert "could not reach the account service" in signed_up.body
    env.database.close()


def test_signup_requires_terms_consent(tmp_path: Path) -> None:
    env = make_web_env(tmp_path, WebEnvOptions(with_account_service=True))
    with RunningServer(env.app) as client:
        setup = client.request("GET", "/setup")
        assert "https://agentsforyou.co/terms.html" in setup.body
        assert "https://agentsforyou.co/privacy.html" in setup.body
        assert "https://agentsforyou.co/rules.html" in setup.body
        form = signup_form(csrf_token(setup.body))
        del form["terms_accepted"]
        refused = client.request("POST", "/setup/signup", form)
        assert refused.status == HTTP_OK
        assert "Agree to the terms of use" in refused.body
        assert "Enter the code we emailed you" not in refused.body
        assert "Create an account" in refused.body
    env.database.close()
