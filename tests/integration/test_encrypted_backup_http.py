from pathlib import Path

from tests.fakes.http_client import RunningServer, csrf_token, login
from tests.fakes.web_env import make_web_env

PASSPHRASE = "correct horse battery staple"
HTTP_OK = 200
HTTP_REDIRECT = 303


def test_settings_encrypted_backup_export_and_restore(tmp_path: Path) -> None:
    env = make_web_env(tmp_path)
    with RunningServer(env.app) as client:
        login(client, env)
        page = client.request("GET", "/settings")
        assert "Encrypted backup" in page.body
        exported = client.request(
            "POST",
            "/settings/backup/export",
            {
                "csrf_token": csrf_token(page.body),
                "passphrase": PASSPHRASE,
                "passphrase_confirm": PASSPHRASE,
            },
        )
        assert exported.status == HTTP_OK
        assert "claims-mailer-backup" in exported.headers.get("Content-Disposition", "")
        assert "Claims Co" not in exported.body
        env.database.connection.execute(
            "UPDATE user_config SET business_name = ? WHERE id = 1", ("Changed Co",)
        )
        page = client.request("GET", "/settings")
        wrong = client.upload_backup(
            "/settings/backup/restore",
            exported.body.encode(),
            "wrong passphrase value",
            csrf_token(page.body),
        )
        assert wrong.status == HTTP_OK
        assert "could not be opened" in wrong.body
        current = env.app_deps.user_config.current()
        assert current is not None and current.business_name == "Changed Co"
        restored = client.upload_backup(
            "/settings/backup/restore",
            exported.body.encode(),
            PASSPHRASE,
            csrf_token(page.body),
        )
        assert restored.status == HTTP_REDIRECT
    current = env.app_deps.user_config.current()
    assert current is not None and current.business_name == "Claims Co"
