from datetime import UTC, datetime
from pathlib import Path

from fastapi.responses import HTMLResponse

from mailer.application.unsubscribing import UnsubscribeDeps
from mailer.domain.records import NewCampaign
from mailer.domain.tokens import make_unsubscribe_token
from mailer.domain.values import EmailAddress
from mailer.infra.db.audit_repository import SqliteAuditRepository
from mailer.infra.db.campaign_repository import SqliteCampaignRepository
from mailer.infra.db.database import Database
from mailer.infra.db.migrator import apply_migrations
from mailer.infra.db.suppression_repository import SqliteSuppressionRepository
from mailer.web.unsubscribe_routes import (
    create_unsubscribe_router,
    unsubscribe_confirm_page,
    unsubscribe_submit,
)

SECRET = b"test-secret-key-with-at-least-32-characters"
EMAIL = EmailAddress("jane@example.com")
NOW = datetime(2026, 12, 8, 12, tzinfo=UTC)
COMPANY_NAME = "Claims Co"
HTTP_OK = 200
HTTP_BAD_REQUEST = 400


def body_text(response: HTMLResponse) -> str:
    return bytes(response.body).decode()


class FixedClock:
    def now(self) -> datetime:
        return NOW


def make_deps(tmp_path: Path) -> tuple[Database, UnsubscribeDeps, str]:
    database = Database(tmp_path / "mailer.sqlite3")
    apply_migrations(
        database,
        Path("src/mailer/infra/db/migrations"),
        tmp_path / "backups",
        NOW,
    )
    campaigns = SqliteCampaignRepository(database)
    campaign_id = campaigns.create(
        NewCampaign("December", "claims.csv", "Subject", "Body", NOW)
    )
    deps = UnsubscribeDeps(
        SECRET,
        SqliteSuppressionRepository(database),
        SqliteAuditRepository(database),
        database,
        FixedClock(),
    )
    token = make_unsubscribe_token(EMAIL, campaign_id, SECRET)
    return database, deps, token


def test_get_unsubscribe_page_does_not_mutate(tmp_path: Path) -> None:
    database, deps, token = make_deps(tmp_path)
    try:
        response = unsubscribe_confirm_page(token, deps, lambda: COMPANY_NAME)
        suppressed = SqliteSuppressionRepository(database).contains(EMAIL)
    finally:
        database.close()

    assert response.status_code == HTTP_OK
    assert "j***@example.com" in body_text(response)
    assert "Confirm unsubscribe" in body_text(response)
    assert suppressed is False


def test_post_unsubscribe_suppresses_address(tmp_path: Path) -> None:
    database, deps, token = make_deps(tmp_path)
    try:
        response = unsubscribe_submit(token, deps, lambda: COMPANY_NAME)
        suppressed = SqliteSuppressionRepository(database).contains(EMAIL)
    finally:
        database.close()

    assert response.status_code == HTTP_OK
    assert "You've been unsubscribed" in body_text(response)
    assert suppressed is True


def test_repeat_post_still_shows_success(tmp_path: Path) -> None:
    database, deps, token = make_deps(tmp_path)
    try:
        unsubscribe_submit(token, deps, lambda: COMPANY_NAME)
        response = unsubscribe_submit(token, deps, lambda: COMPANY_NAME)
        confirm = unsubscribe_confirm_page(token, deps, lambda: COMPANY_NAME)
        count = SqliteSuppressionRepository(database).count()
    finally:
        database.close()

    assert response.status_code == HTTP_OK
    assert "You've been unsubscribed" in body_text(response)
    assert "You've been unsubscribed" in body_text(confirm)
    assert count == 1


def test_tampered_token_shows_invalid_page_without_mutating(tmp_path: Path) -> None:
    database, deps, token = make_deps(tmp_path)
    payload, tag = token.split(".")
    tampered = f"{payload}.{'A' if tag[0] != 'A' else 'B'}{tag[1:]}"
    try:
        get_response = unsubscribe_confirm_page(tampered, deps, lambda: COMPANY_NAME)
        post_response = unsubscribe_submit(tampered, deps, lambda: COMPANY_NAME)
        suppressed = SqliteSuppressionRepository(database).contains(EMAIL)
    finally:
        database.close()

    assert get_response.status_code == HTTP_BAD_REQUEST
    assert post_response.status_code == HTTP_BAD_REQUEST
    assert "This link isn't valid" in body_text(get_response)
    assert suppressed is False


def test_router_registers_get_and_post_unsubscribe_routes(tmp_path: Path) -> None:
    database, deps, _token = make_deps(tmp_path)
    try:
        router = create_unsubscribe_router(deps, lambda: COMPANY_NAME)
    finally:
        database.close()

    routes = {
        (getattr(route, "path", ""), method)
        for route in router.routes
        for method in getattr(route, "methods", set())
    }
    assert ("/unsubscribe/{token}", "GET") in routes
    assert ("/unsubscribe/{token}", "POST") in routes
