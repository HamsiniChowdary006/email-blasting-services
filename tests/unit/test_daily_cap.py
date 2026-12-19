import pytest
from tests.fakes.user_config import sample_draft

from mailer.config import Settings
from mailer.domain.errors import Err, Ok, ProgrammerError
from mailer.domain.user_config import MAX_DAILY_CAP, DailyCap, parse_user_config

APPROVED_CAP = 300


def test_daily_cap_maximum_is_300() -> None:
    assert MAX_DAILY_CAP == APPROVED_CAP
    assert DailyCap(APPROVED_CAP).value == APPROVED_CAP
    with pytest.raises(ProgrammerError):
        DailyCap(APPROVED_CAP + 1)


def test_settings_defaults_use_300_cap_and_ramp() -> None:
    fields = Settings.__dataclass_fields__

    assert fields["daily_cap"].default == APPROVED_CAP
    assert fields["ramp_caps"].default == (50, 100, 150, 200, 250, 300)


def test_user_config_rejects_cap_above_300() -> None:
    result = parse_user_config(sample_draft(daily_cap="301"))

    assert isinstance(result, Err)
    assert any(error.field == "daily_cap" for error in result.error)


def test_user_config_accepts_cap_of_300() -> None:
    result = parse_user_config(sample_draft(daily_cap="300"))

    assert isinstance(result, Ok)
    assert result.value.daily_cap.value == APPROVED_CAP
