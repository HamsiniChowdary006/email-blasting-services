from pathlib import Path

import pytest

from mailer.domain.errors import IllegalTransition
from mailer.domain.states import TRANSITIONS, RecipientStatus, transition


def test_every_legal_recipient_transition_is_allowed() -> None:
    for current, target in TRANSITIONS:
        assert transition(current, target) is target


@pytest.mark.parametrize("current", RecipientStatus)
@pytest.mark.parametrize("target", RecipientStatus)
def test_every_undeclared_recipient_transition_is_rejected(
    current: RecipientStatus, target: RecipientStatus
) -> None:
    if (current, target) in TRANSITIONS:
        return

    with pytest.raises(IllegalTransition):
        transition(current, target)


def test_transition_table_matches_architecture_documentation() -> None:
    architecture = Path("docs/ARCHITECTURE.md").read_text(encoding="utf-8")
    section = architecture.split("## 7. Recipient state machine", maxsplit=1)[1]
    table = section.split("Terminal:", maxsplit=1)[0]
    documented = {
        (RecipientStatus(parts[1].strip()), RecipientStatus(parts[2].strip()))
        for line in table.splitlines()
        if line.startswith("|")
        and not line.startswith("| From")
        and not line.startswith("|------")
        for parts in [line.split("|")]
    }

    assert documented == TRANSITIONS
