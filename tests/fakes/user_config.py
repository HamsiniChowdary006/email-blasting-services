from dataclasses import replace
from datetime import datetime

from mailer.domain.errors import Ok
from mailer.domain.user_config import (
    DailyCap,
    SecretName,
    SecretValue,
    UserConfig,
    UserConfigDraft,
    parse_user_config,
)


def sample_draft(**overrides: str) -> UserConfigDraft:
    values = {
        "business_name": "Claims Co",
        "business_domain": "example.com",
        "from_name": "Claims Team",
        "from_address": "sender@send.example.com",
        "reply_to_address": "reply@example.com",
        "postal_address": "1 Main Street, Springfield, IL 62701",
        "daily_cap": "300",
        "ses_region": "us-east-1",
        "ses_access_key_id": "",
    }
    values.update(overrides)
    return UserConfigDraft(**values)


def sample_user_config(**overrides: str) -> UserConfig:
    result = parse_user_config(sample_draft(**overrides))
    assert isinstance(result, Ok)
    return result.value


class FakeUserConfigProvider:
    def __init__(self, config: UserConfig | None = None) -> None:
        self.config: UserConfig | None = (
            sample_user_config() if config is None else config
        )

    def current(self) -> UserConfig | None:
        return self.config


class FakeUserConfigRepository:
    def __init__(self, config: UserConfig | None = None) -> None:
        self.config = config
        self.saved_at: datetime | None = None

    def get(self) -> UserConfig | None:
        return self.config

    def save(self, config: UserConfig, now: datetime) -> None:
        self.config = config
        self.saved_at = now


class FakeSecretStore:
    def __init__(self) -> None:
        self.values: dict[SecretName, SecretValue] = {}

    def get(self, name: SecretName) -> SecretValue | None:
        return self.values.get(name)

    def set(self, name: SecretName, value: SecretValue) -> None:
        self.values[name] = value

    def delete(self, name: SecretName) -> None:
        self.values.pop(name, None)


def config_with_cap(cap: int) -> UserConfig:
    return replace(sample_user_config(), daily_cap=DailyCap(cap))
