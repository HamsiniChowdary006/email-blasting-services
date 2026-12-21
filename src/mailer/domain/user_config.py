import re
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import NewType

from mailer.domain.errors import Err, Ok, ProgrammerError, Result
from mailer.domain.rendering import SenderIdentity
from mailer.domain.schedule_types import SchedulerConfig
from mailer.domain.screening import (
    ScreeningIdentity,
    ScreeningViolation,
    domain_within,
    identity_field_violations,
    sender_domain,
)
from mailer.domain.values import (
    DELETE_CHARACTER,
    FIRST_PRINTABLE_ASCII,
    EmailAddress,
    email_address,
    valid_domain,
)

SecretName = NewType("SecretName", str)
SES_SECRET_NAME = SecretName("ses_secret_access_key")

MAX_DAILY_CAP = 300
MAX_NAME_LENGTH = 120
MAX_POSTAL_ADDRESS_LENGTH = 500
MIN_SECRET_LENGTH = 8
MAX_SECRET_LENGTH = 512
REGION_PATTERN = re.compile(r"^[a-z]{2}(-[a-z]+)+-[0-9]+$")
ACCESS_KEY_PATTERN = re.compile(r"^[A-Z0-9]{16,128}$")
CAP_PATTERN = re.compile(r"^[0-9]+$")
SPACE_CHARACTER = 0x20


class ConfigErrorKind(Enum):
    REQUIRED = "required"
    TOO_LONG = "too_long"
    INVALID_FORMAT = "invalid_format"
    OUT_OF_RANGE = "out_of_range"
    CONTROL_CHARACTERS = "control_characters"
    DOMAIN_MISMATCH = "domain_mismatch"
    IMPERSONATION_BLOCKED = "impersonation_blocked"


@dataclass(frozen=True)
class ConfigFieldError:
    field: str
    kind: ConfigErrorKind


@dataclass(frozen=True)
class DailyCap:
    value: int

    def __post_init__(self) -> None:
        if not 1 <= self.value <= MAX_DAILY_CAP:
            raise ProgrammerError(f"DailyCap must be between 1 and {MAX_DAILY_CAP}.")


@dataclass(frozen=True)
class DomainName:
    value: str

    def __post_init__(self) -> None:
        if not valid_domain_name(self.value):
            raise ProgrammerError("DomainName must be a valid lowercase domain.")


@dataclass(frozen=True)
class SesRegion:
    value: str

    def __post_init__(self) -> None:
        if REGION_PATTERN.fullmatch(self.value) is None:
            raise ProgrammerError("SesRegion must look like us-east-1.")


@dataclass(frozen=True)
class SesAccessKeyId:
    value: str

    def __post_init__(self) -> None:
        if ACCESS_KEY_PATTERN.fullmatch(self.value) is None:
            raise ProgrammerError("SesAccessKeyId must be uppercase alphanumerics.")


@dataclass(frozen=True)
class SecretValue:
    value: str = field(repr=False)

    def __post_init__(self) -> None:
        if secret_error(self.value) is not None:
            raise ProgrammerError("SecretValue must be a plausible secret.")


@dataclass(frozen=True)
class UserConfig:
    business_name: str
    business_domain: DomainName
    from_name: str
    from_address: EmailAddress
    reply_to_address: EmailAddress
    postal_address: str
    daily_cap: DailyCap
    ses_region: SesRegion
    ses_access_key_id: SesAccessKeyId | None

    def __post_init__(self) -> None:
        checks = (
            name_error("business_name", self.business_name) is None,
            name_error("from_name", self.from_name) is None,
            postal_error(self.postal_address) is None,
            sender_on_business_domain(self.from_address, self.business_domain),
        )
        if not all(checks):
            raise ProgrammerError("UserConfig fields must already be validated.")


@dataclass(frozen=True)
class UserConfigDraft:
    business_name: str
    business_domain: str
    from_name: str
    from_address: str
    reply_to_address: str
    postal_address: str
    daily_cap: str
    ses_region: str
    ses_access_key_id: str


@dataclass(frozen=True)
class SesCredentials:
    region: SesRegion
    access_key_id: SesAccessKeyId | None
    secret: SecretValue | None = field(default=None, repr=False)


def valid_domain_name(value: str) -> bool:
    return value == value.lower() and value.isascii() and valid_domain(value)


def sender_on_business_domain(address: EmailAddress, domain: DomainName) -> bool:
    return domain_within(sender_domain(address), domain.value)


def parse_user_config(
    draft: UserConfigDraft,
) -> Result[UserConfig, tuple[ConfigFieldError, ...]]:
    errors: list[ConfigFieldError] = []
    business_name = parsed_name("business_name", draft.business_name, errors)
    from_name = parsed_name("from_name", draft.from_name, errors)
    postal_address = parsed_postal(draft.postal_address, errors)
    domain = parsed_domain(draft.business_domain, errors)
    from_address = parsed_email("from_address", draft.from_address, errors)
    reply_to = parsed_email("reply_to_address", draft.reply_to_address, errors)
    cap = parsed_cap(draft.daily_cap, errors)
    region = parsed_region(draft.ses_region, errors)
    access_key = parsed_access_key(draft.ses_access_key_id, errors)
    if domain is not None and from_address is not None:
        if not sender_on_business_domain(from_address, domain):
            errors.append(
                ConfigFieldError("from_address", ConfigErrorKind.DOMAIN_MISMATCH)
            )
    if errors:
        return Err(tuple(errors))
    assert domain is not None
    assert from_address is not None
    assert reply_to is not None
    assert cap is not None
    assert region is not None
    return Ok(
        UserConfig(
            business_name,
            domain,
            from_name,
            from_address,
            reply_to,
            postal_address,
            cap,
            region,
            access_key,
        )
    )


def secret_error(raw: str) -> ConfigFieldError | None:
    value = raw.strip()
    if not value:
        return ConfigFieldError("ses_secret", ConfigErrorKind.REQUIRED)
    if len(value) < MIN_SECRET_LENGTH:
        return ConfigFieldError("ses_secret", ConfigErrorKind.INVALID_FORMAT)
    if len(value) > MAX_SECRET_LENGTH:
        return ConfigFieldError("ses_secret", ConfigErrorKind.TOO_LONG)
    if any(
        character.isspace() or ord(character) < FIRST_PRINTABLE_ASCII
        for character in value
    ):
        return ConfigFieldError("ses_secret", ConfigErrorKind.CONTROL_CHARACTERS)
    return None


def parse_secret_value(raw: str) -> Result[SecretValue, ConfigFieldError]:
    error = secret_error(raw)
    if error is not None:
        return Err(error)
    return Ok(SecretValue(raw.strip()))


def draft_from_config(config: UserConfig) -> UserConfigDraft:
    return UserConfigDraft(
        business_name=config.business_name,
        business_domain=config.business_domain.value,
        from_name=config.from_name,
        from_address=config.from_address.value,
        reply_to_address=config.reply_to_address.value,
        postal_address=config.postal_address,
        daily_cap=str(config.daily_cap.value),
        ses_region=config.ses_region.value,
        ses_access_key_id=(
            config.ses_access_key_id.value if config.ses_access_key_id else ""
        ),
    )


def sender_identity(config: UserConfig) -> SenderIdentity:
    return SenderIdentity(
        config.from_address,
        config.reply_to_address,
        config.business_name,
        config.postal_address,
        config.from_name,
    )


def screening_identity(config: UserConfig) -> ScreeningIdentity:
    return ScreeningIdentity(
        config.from_name,
        config.from_address,
        config.business_domain.value,
    )


def identity_violations(
    config: UserConfig,
) -> tuple[tuple[str, ScreeningViolation], ...]:
    return identity_field_violations(
        screening_identity(config),
        config.business_name,
        config.reply_to_address.value,
    )


def identity_field_errors(config: UserConfig) -> tuple[ConfigFieldError, ...]:
    fields = dict.fromkeys(field_name for field_name, _v in identity_violations(config))
    return tuple(
        ConfigFieldError(field_name, ConfigErrorKind.IMPERSONATION_BLOCKED)
        for field_name in fields
    )


def scheduler_config_with_cap(
    base: SchedulerConfig, config: UserConfig
) -> SchedulerConfig:
    return replace(base, daily_cap=min(base.daily_cap, config.daily_cap.value))


def name_error(field_name: str, value: str) -> ConfigFieldError | None:
    if not value.strip():
        return ConfigFieldError(field_name, ConfigErrorKind.REQUIRED)
    if len(value.strip()) > MAX_NAME_LENGTH:
        return ConfigFieldError(field_name, ConfigErrorKind.TOO_LONG)
    if any(
        ord(character) < SPACE_CHARACTER or ord(character) == DELETE_CHARACTER
        for character in value
    ):
        return ConfigFieldError(field_name, ConfigErrorKind.CONTROL_CHARACTERS)
    if field_name == "from_name" and any(mark in value for mark in '<>"'):
        return ConfigFieldError(field_name, ConfigErrorKind.INVALID_FORMAT)
    return None


def postal_error(value: str) -> ConfigFieldError | None:
    if not value.strip():
        return ConfigFieldError("postal_address", ConfigErrorKind.REQUIRED)
    if len(value.strip()) > MAX_POSTAL_ADDRESS_LENGTH:
        return ConfigFieldError("postal_address", ConfigErrorKind.TOO_LONG)
    unsafe = [
        character
        for character in value
        if (ord(character) < SPACE_CHARACTER and character != "\n")
        or ord(character) == DELETE_CHARACTER
    ]
    if unsafe:
        return ConfigFieldError("postal_address", ConfigErrorKind.CONTROL_CHARACTERS)
    return None


def parsed_name(field_name: str, raw: str, errors: list[ConfigFieldError]) -> str:
    error = name_error(field_name, raw)
    if error is not None:
        errors.append(error)
        return ""
    return raw.strip()


def parsed_postal(raw: str, errors: list[ConfigFieldError]) -> str:
    error = postal_error(raw)
    if error is not None:
        errors.append(error)
        return ""
    return raw.strip()


def parsed_domain(raw: str, errors: list[ConfigFieldError]) -> DomainName | None:
    value = raw.strip().lower()
    if not value:
        errors.append(ConfigFieldError("business_domain", ConfigErrorKind.REQUIRED))
        return None
    if not valid_domain_name(value):
        errors.append(
            ConfigFieldError("business_domain", ConfigErrorKind.INVALID_FORMAT)
        )
        return None
    return DomainName(value)


def parsed_email(
    field_name: str, raw: str, errors: list[ConfigFieldError]
) -> EmailAddress | None:
    if not raw.strip():
        errors.append(ConfigFieldError(field_name, ConfigErrorKind.REQUIRED))
        return None
    result = email_address(raw)
    if isinstance(result, Err):
        errors.append(ConfigFieldError(field_name, ConfigErrorKind.INVALID_FORMAT))
        return None
    return result.value


def parsed_cap(raw: str, errors: list[ConfigFieldError]) -> DailyCap | None:
    value = raw.strip()
    if not value:
        errors.append(ConfigFieldError("daily_cap", ConfigErrorKind.REQUIRED))
        return None
    if CAP_PATTERN.fullmatch(value) is None:
        errors.append(ConfigFieldError("daily_cap", ConfigErrorKind.INVALID_FORMAT))
        return None
    cap = int(value)
    if not 1 <= cap <= MAX_DAILY_CAP:
        errors.append(ConfigFieldError("daily_cap", ConfigErrorKind.OUT_OF_RANGE))
        return None
    return DailyCap(cap)


def parsed_region(raw: str, errors: list[ConfigFieldError]) -> SesRegion | None:
    value = raw.strip().lower()
    if not value:
        errors.append(ConfigFieldError("ses_region", ConfigErrorKind.REQUIRED))
        return None
    if REGION_PATTERN.fullmatch(value) is None:
        errors.append(ConfigFieldError("ses_region", ConfigErrorKind.INVALID_FORMAT))
        return None
    return SesRegion(value)


def parsed_access_key(
    raw: str, errors: list[ConfigFieldError]
) -> SesAccessKeyId | None:
    value = raw.strip()
    if not value:
        return None
    if ACCESS_KEY_PATTERN.fullmatch(value) is None:
        errors.append(
            ConfigFieldError("ses_access_key_id", ConfigErrorKind.INVALID_FORMAT)
        )
        return None
    return SesAccessKeyId(value)
