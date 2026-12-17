from pathlib import Path

from tests.fakes.sending import (
    START,
    SendingEnvOptions,
    add_scheduled_campaign,
    emails,
    make_sending_env,
)
from tests.fakes.user_config import sample_user_config

from mailer.application.sending import tick
from mailer.domain.rendering import RenderedMessage

CONFIGURED_CAP = 2


def test_sending_uses_configured_identity_address_and_cap(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=10))
    env.user_config.config = sample_user_config(
        business_name="Acme Widgets",
        business_domain="acme.example.org",
        from_name="Acme Team",
        from_address="hello@send.acme.example.org",
        reply_to_address="support@acme.example.org",
        postal_address="42 Widget Way, Austin, TX 78701",
        daily_cap="2",
    )
    add_scheduled_campaign(env, emails(4), START)
    try:
        first = tick(env.deps)
        second = tick(env.deps)
    finally:
        env.database.close()

    assert first.sent == CONFIGURED_CAP
    assert second.claimed == 0
    assert second.idle_reason == "daily_cap"
    assert len(env.gateway.sent_messages) == CONFIGURED_CAP
    for message in env.gateway.sent_messages:
        assert isinstance(message, RenderedMessage)
        assert message.from_name == "Acme Team"
        assert message.from_address.value == "hello@send.acme.example.org"
        assert message.reply_to.value == "support@acme.example.org"
        assert "Acme Widgets" in message.text_body
        assert "42 Widget Way, Austin, TX 78701" in message.text_body
        assert "Unsubscribe:" in message.text_body
        headers = dict(message.headers)
        assert headers["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
        assert headers["List-Unsubscribe"].startswith("<https://")


def test_sending_is_idle_without_user_config(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=10))
    env.user_config.config = None
    add_scheduled_campaign(env, emails(2), START)
    try:
        report = tick(env.deps)
    finally:
        env.database.close()

    assert report.claimed == 0
    assert report.sent == 0
    assert report.idle_reason == "not_configured"
    assert env.gateway.sent_messages == ()


def test_config_change_applies_to_next_tick_without_restart(tmp_path: Path) -> None:
    env = make_sending_env(tmp_path, SendingEnvOptions(tick_limit=10))
    add_scheduled_campaign(env, emails(2), START)
    try:
        env.user_config.config = sample_user_config(
            business_name="Before Rename", daily_cap="1"
        )
        first = tick(env.deps)
        env.user_config.config = sample_user_config(
            business_name="After Rename", daily_cap="5"
        )
        second = tick(env.deps)
    finally:
        env.database.close()

    assert first.sent == 1
    assert second.sent == 1
    bodies = [message.text_body for message in env.gateway.sent_messages]
    assert "Before Rename" in bodies[0]
    assert "After Rename" in bodies[1]
