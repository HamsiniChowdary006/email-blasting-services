import json
from dataclasses import replace
from datetime import timedelta
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from openpyxl import Workbook  # type: ignore[import-untyped]
from tests.fakes.sending import (
    SendingEnvOptions,
    add_scheduled_campaign,
    emails,
    make_sending_env,
)
from tests.fakes.service_env import (
    ADMIN_TOKEN,
    JsonClient,
    ServiceEnv,
    issue_activation_notice,
    make_service_env,
    running_client,
    sign_checklist,
)
from tests.fakes.user_config import FakeSecretStore, sample_user_config
from tools import verify_bundle

from mailer.application.account_gate import AccountGateDeps, AccountGateService
from mailer.application.sending import tick
from mailer.domain.account import DocumentUpload, GateKind, SignupDetails
from mailer.domain.errors import Err, Ok
from mailer.domain.import_types import ImportLimits
from mailer.infra.files.xlsx_reader import XlsxRecipientReader
from mailer.infra.system.account_service import HttpAccountService
from mailer.infra.system.license import GatedLicenseProvider
from mailer.infra.system.license_token import Ed25519LicenseVerifier

HTTP_OK = 200
HTTP_FORBIDDEN = 403
HTTP_NOT_FOUND = 404
HTTP_TOO_LARGE = 413
OVERSIZED_JSON_BYTES = 200_000
OVERSIZED_WEBHOOK_BYTES = 3_000_000
BOMB_ENTRY_BYTES = 40_000_000
DETAILS = SignupDetails(
    "Ada Owner",
    "Acme Claims",
    "ada@acme.test",
    "acme.test",
    "Send claim updates.",
)


def test_service_rejects_oversized_json_body(tmp_path: Path) -> None:
    env = make_service_env(tmp_path / "service")
    with running_client(env) as server:
        client = JsonClient(server.base_url)
        payload = json.dumps({"email": "a" * OVERSIZED_JSON_BYTES}).encode()
        response = client.request_raw(
            "POST",
            "/accounts/login/request",
            payload,
            {"Content-Type": "application/json"},
        )
    assert response.status == HTTP_TOO_LARGE
    assert response.body["error"] == "body_too_large"
    env.database.close()


def test_service_rejects_oversized_webhook_body(tmp_path: Path) -> None:
    env = make_service_env(tmp_path / "service")
    with running_client(env) as server:
        client = JsonClient(server.base_url)
        response = client.request_raw(
            "POST",
            "/webhooks/didit",
            b"x" * OVERSIZED_WEBHOOK_BYTES,
            {"Content-Type": "application/json"},
        )
    assert response.status == HTTP_TOO_LARGE
    env.database.close()


def test_service_document_upload_keeps_large_body_allowance(tmp_path: Path) -> None:
    env = make_service_env(tmp_path / "service")
    with running_client(env) as server:
        client = JsonClient(server.base_url)
        payload = json.dumps(
            {
                "kind": "government_id",
                "filename": "id.pdf",
                "content_type": "application/pdf",
                "content_base64": "A" * OVERSIZED_JSON_BYTES,
            }
        ).encode()
        response = client.request_raw(
            "POST",
            "/accounts/1/documents",
            payload,
            {"Content-Type": "application/json"},
        )
    assert response.status != HTTP_TOO_LARGE
    env.database.close()


def test_service_does_not_publish_openapi_schema(tmp_path: Path) -> None:
    env = make_service_env(tmp_path / "service")
    with running_client(env) as server:
        client = JsonClient(server.base_url)
        assert client.request("GET", "/openapi.json").status == HTTP_NOT_FOUND
        assert client.request("GET", "/docs").status == HTTP_NOT_FOUND
        assert client.request("GET", "/redoc").status == HTTP_NOT_FOUND
    env.database.close()


def workbook_bytes() -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    assert sheet is not None
    sheet.append(["email", "first_name"])
    sheet.append(["jane@example.com", "Jane"])
    buffer = BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def test_xlsx_with_huge_uncompressed_entry_is_rejected() -> None:
    buffer = BytesIO(workbook_bytes())
    with ZipFile(buffer, "a", ZIP_DEFLATED) as archive:
        archive.writestr("xl/extra.bin", b"\0" * BOMB_ENTRY_BYTES)
    result = XlsxRecipientReader().read(buffer.getvalue(), ImportLimits())
    assert isinstance(result, Err)


def test_xlsx_with_too_many_entries_is_rejected() -> None:
    buffer = BytesIO(workbook_bytes())
    with ZipFile(buffer, "a", ZIP_DEFLATED) as archive:
        for index in range(300):
            archive.writestr(f"xl/extra-{index}.bin", b"x")
    result = XlsxRecipientReader().read(buffer.getvalue(), ImportLimits())
    assert isinstance(result, Err)


def test_bundle_verifier_rejects_source_and_debug_files(tmp_path: Path) -> None:
    bundle = tmp_path / "ClaimsMailer"
    (bundle / "_internal" / "mailer").mkdir(parents=True)
    (bundle / "ClaimsMailer.exe").write_bytes(b"MZ")
    (bundle / "_internal" / "mailer" / "desktop.py").write_text("x = 1\n")
    (bundle / "_internal" / "app.js.map").write_text("{}")
    (bundle / "_internal" / "ClaimsMailer.pdb").write_bytes(b"debug")
    problems = verify_bundle.bundle_problems(bundle)
    assert any("desktop.py" in problem for problem in problems)
    assert any("app.js.map" in problem for problem in problems)
    assert any("ClaimsMailer.pdb" in problem for problem in problems)


def test_bundle_manifest_is_deterministic_and_sorted(tmp_path: Path) -> None:
    bundle = tmp_path / "ClaimsMailer"
    (bundle / "_internal").mkdir(parents=True)
    (bundle / "ClaimsMailer.exe").write_bytes(b"MZ")
    (bundle / "_internal" / "base_library.zip").write_bytes(b"zip-bytes")
    (bundle / "_internal" / "python312.dll").write_bytes(b"dll-bytes")
    first = verify_bundle.manifest_lines(bundle)
    second = verify_bundle.manifest_lines(bundle)
    assert first == second
    paths = [line.split("  ", 1)[1] for line in first]
    assert paths == sorted(paths)
    assert verify_bundle.bundle_problems(bundle) == []


def activate_account(
    gate: AccountGateService, service: ServiceEnv, base_url: str
) -> None:
    pending_profile = gate.profile()
    assert pending_profile is not None
    for kind in (
        "government_id",
        "business_registration",
        "authorisation_proof",
    ):
        uploaded = gate.upload_document(
            DocumentUpload(
                kind,
                f"{kind}.pdf",
                "application/pdf",
                b"%PDF-1.4\n" + f"document-{kind} ".encode() * 8,
            )
        )
        assert isinstance(uploaded, Ok), uploaded
    sign_checklist(service, pending_profile.account_id)
    admin = JsonClient(base_url)
    admin_login = admin.request("POST", "/admin/login", {"admin_token": ADMIN_TOKEN})
    assert admin_login.status == HTTP_OK
    admin_cookie = admin_login.headers.get("set-cookie", "").split(";", 1)[0]
    approved = admin.request(
        "POST",
        f"/admin/accounts/{pending_profile.account_id}/review",
        {"decision": "approve", "note": "checklist checked"},
        {
            "Cookie": admin_cookie,
            "X-CSRF-Token": str(admin_login.body["csrf_token"]),
        },
    )
    assert approved.status == HTTP_OK, approved.body
    issue_activation_notice(service, pending_profile.account_id)
    assert isinstance(gate.check_verification(), Ok)
    assert isinstance(gate.check_verification(), Ok)


def test_admin_suspend_locks_sending_within_refresh_grace(tmp_path: Path) -> None:
    service = make_service_env(tmp_path / "service")
    env = make_sending_env(
        tmp_path / "desktop",
        SendingEnvOptions(start=service.clock.now()),
    )
    env.user_config.config = sample_user_config(
        business_domain="acme.test",
        from_address="hello@send.acme.test",
        reply_to_address="ada@acme.test",
    )
    with running_client(service) as server:
        gate = AccountGateService(
            AccountGateDeps(
                HttpAccountService(server.base_url),
                FakeSecretStore(),
                env.clock,
                Ed25519LicenseVerifier(),
                required=True,
            )
        )
        provider = GatedLicenseProvider(env.deps.runtime.license_provider, gate)
        env.deps = replace(
            env.deps, runtime=replace(env.deps.runtime, license_provider=provider)
        )
        assert isinstance(gate.signup(DETAILS), Ok)
        assert isinstance(gate.verify_code(service.mailer.sent[-1].code), Ok)
        stored = gate.snapshot()
        assert stored is not None and stored.proof is not None
        service.dns.add(stored.proof.txt_name, stored.proof.txt_value)
        assert isinstance(gate.check_verification(), Ok)
        activate_account(gate, service, server.base_url)
        assert gate.state().kind is GateKind.ACTIVE
        stored = gate.snapshot()
        assert stored is not None and stored.license_token
        profile = gate.profile()
        assert profile is not None
        add_scheduled_campaign(env, emails(1), env.clock.now())
        assert tick(env.deps).sent == 1

        client = JsonClient(server.base_url)
        login = client.request("POST", "/admin/login", {"admin_token": ADMIN_TOKEN})
        assert login.status == HTTP_OK
        cookie = login.headers["set-cookie"].split(";", 1)[0]
        admin_headers = {
            "Cookie": cookie,
            "X-CSRF-Token": str(login.body["csrf_token"]),
        }
        suspended = client.request(
            "POST",
            f"/admin/accounts/{profile.account_id}/suspend",
            {"note": "kill switch test"},
            admin_headers,
        )
        assert suspended.status == HTTP_OK

        refreshed = client.request(
            "POST",
            f"/accounts/{profile.account_id}/license/refresh",
            {"license_token": stored.license_token},
            {"Authorization": f"Bearer {stored.account_token}"},
        )
        assert refreshed.status == HTTP_FORBIDDEN

        env.clock.value += timedelta(minutes=16)
        service.clock.value += timedelta(minutes=16)
        add_scheduled_campaign(env, emails(1, "later"), env.clock.now())
        blocked = tick(env.deps)
        assert blocked.sent == 0
        assert blocked.idle_reason == "license_suspended"
        assert gate.state().kind is GateKind.SUSPENDED
        assert len(env.gateway.messages) == 1
    env.database.close()
    service.database.close()
