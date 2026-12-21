from dataclasses import dataclass, fields

from mailer.domain.errors import Err, Ok, Result
from mailer.domain.ports import (
    AuditRepository,
    Clock,
    SecretStore,
    Transactions,
    UserConfigRepository,
)
from mailer.domain.user_config import (
    SES_SECRET_NAME,
    ConfigErrorKind,
    ConfigFieldError,
    SecretValue,
    SesCredentials,
    UserConfig,
    UserConfigDraft,
    draft_from_config,
    identity_field_errors,
    parse_secret_value,
    parse_user_config,
)


@dataclass(frozen=True)
class UserConfigDeps:
    repository: UserConfigRepository
    secret_store: SecretStore
    audit: AuditRepository
    transactions: Transactions
    clock: Clock


class UserConfigService:
    def __init__(self, deps: UserConfigDeps) -> None:
        self._deps = deps

    def current(self) -> UserConfig | None:
        return self._deps.repository.get()

    def secret_stored(self) -> bool:
        return self._deps.secret_store.get(SES_SECRET_NAME) is not None

    def credentials(self) -> SesCredentials | None:
        config = self.current()
        if config is None:
            return None
        secret = None
        if config.ses_access_key_id is not None:
            secret = self._deps.secret_store.get(SES_SECRET_NAME)
        return SesCredentials(config.ses_region, config.ses_access_key_id, secret)

    def save(
        self, draft: UserConfigDraft, secret_text: str, remove_secret: bool
    ) -> Result[UserConfig, tuple[ConfigFieldError, ...]]:
        errors = list(save_errors(draft, secret_text, remove_secret))
        parsed = parse_user_config(draft)
        if isinstance(parsed, Err):
            errors.extend(parsed.error)
        secret = parsed_secret(secret_text, errors)
        if isinstance(parsed, Ok):
            errors.extend(identity_field_errors(parsed.value))
        if errors or isinstance(parsed, Err):
            return Err(tuple(errors))
        config = parsed.value
        changed = changed_fields(self.current(), config)
        if secret is not None or remove_secret:
            changed = (*changed, "ses_secret")
        self.apply_secret(secret, remove_secret)
        now = self._deps.clock.now()
        with self._deps.transactions.transaction():
            self._deps.repository.save(config, now)
            self._deps.audit.append(
                now, "client", "user_config_saved", {"fields": ",".join(changed)}
            )
        return Ok(config)

    def seed(self, config: UserConfig, secret: SecretValue | None) -> bool:
        if self.current() is not None:
            return False
        if identity_field_errors(config):
            return False
        if secret is not None:
            self._deps.secret_store.set(SES_SECRET_NAME, secret)
        now = self._deps.clock.now()
        with self._deps.transactions.transaction():
            self._deps.repository.save(config, now)
            self._deps.audit.append(now, "system", "user_config_seeded", {})
        return True

    def apply_secret(self, secret: SecretValue | None, remove_secret: bool) -> None:
        if remove_secret:
            self._deps.secret_store.delete(SES_SECRET_NAME)
        elif secret is not None:
            self._deps.secret_store.set(SES_SECRET_NAME, secret)


def save_errors(
    draft: UserConfigDraft, secret_text: str, remove_secret: bool
) -> tuple[ConfigFieldError, ...]:
    errors: list[ConfigFieldError] = []
    if secret_text.strip() and remove_secret:
        errors.append(ConfigFieldError("ses_secret", ConfigErrorKind.INVALID_FORMAT))
    if secret_text.strip() and not draft.ses_access_key_id.strip():
        errors.append(ConfigFieldError("ses_access_key_id", ConfigErrorKind.REQUIRED))
    return tuple(errors)


def parsed_secret(
    secret_text: str, errors: list[ConfigFieldError]
) -> SecretValue | None:
    if not secret_text.strip():
        return None
    result = parse_secret_value(secret_text)
    if isinstance(result, Err):
        errors.append(result.error)
        return None
    return result.value


def changed_fields(previous: UserConfig | None, config: UserConfig) -> tuple[str, ...]:
    if previous is None:
        return tuple(field.name for field in fields(UserConfigDraft))
    before = draft_from_config(previous)
    after = draft_from_config(config)
    return tuple(
        field.name
        for field in fields(UserConfigDraft)
        if getattr(before, field.name) != getattr(after, field.name)
    )
