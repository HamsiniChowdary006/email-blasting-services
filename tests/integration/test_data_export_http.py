from pathlib import Path

from tests.fakes.http_client import RunningServer, csrf_token, login
from tests.fakes.web_env import make_web_env

HTTP_OK = 200
HTTP_REDIRECT = 303
CSV_TEXT = (
    "email,first_name,last_name,company,list_type\n"
    "jane@example.com,Jane,Doe,Acme,cold\n"
    "bob@example.com,Bob,Smith,Globex,opt_in\n"
)


def test_contacts_and_campaigns_export_downloads(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            assert login(client, env).status == HTTP_REDIRECT
            page = client.request("GET", "/step1")
            uploaded = client.upload(
                "/upload", "december.csv", CSV_TEXT.encode(), csrf_token(page.body)
            )
            assert uploaded.status == HTTP_OK

            home = client.request("GET", "/")
            assert "Your data" in home.body
            assert "/export/contacts.csv" in home.body
            assert "/export/campaigns.csv" in home.body

            contacts = client.request("GET", "/export/contacts.csv")
            assert contacts.status == HTTP_OK
            assert "jane@example.com,Jane,Doe,Acme,cold" in contacts.body
            assert "bob@example.com,Bob,Smith,Globex,opt_in" in contacts.body
            assert "contacts.csv" in contacts.headers.get("Content-Disposition", "")

            campaigns = client.request("GET", "/export/campaigns.csv")
            assert campaigns.status == HTTP_OK
            assert "december" in campaigns.body
            assert "campaigns.csv" in campaigns.headers.get("Content-Disposition", "")
    finally:
        env.database.close()


def test_data_export_requires_sign_in(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    try:
        with RunningServer(env.app) as client:
            response = client.request("GET", "/export/contacts.csv")
            assert response.status != HTTP_OK
            assert "jane@example.com" not in response.body
    finally:
        env.database.close()
