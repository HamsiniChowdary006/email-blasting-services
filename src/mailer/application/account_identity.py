from dataclasses import replace
from typing import Callable

from mailer.application.account_state import StoredAccount
from mailer.domain.account import (
    AccountServiceError,
    AccountServiceErrorKind,
    IdentityCheckLaunch,
    not_signed_in_error,
)
from mailer.domain.account_ports import AccountService
from mailer.domain.errors import Err, Result

GENERIC_IDENTITY_REFUSALS = frozenset(
    {
        "verification_in_progress",
        "identity_check_in_progress",
        "identity_check_already_passed",
    }
)


class IdentityCheckGate:
    def __init__(
        self,
        service: Callable[[], AccountService | None],
        snapshot: Callable[[], StoredAccount | None],
        save: Callable[[StoredAccount], None],
        audit: Callable[[str, dict[str, str]], None],
    ) -> None:
        self._service = service
        self._snapshot = snapshot
        self._save = save
        self._audit = audit

    def start(self) -> Result[IdentityCheckLaunch, AccountServiceError]:
        service = self._service()
        if service is None:
            return Err(not_configured_error())
        stored = self._snapshot()
        if stored is None or stored.profile is None:
            return Err(not_signed_in_error())
        result = service.start_identity_check(
            stored.profile.account_id, stored.account_token
        )
        if isinstance(result, Err):
            if result.error.code in GENERIC_IDENTITY_REFUSALS:
                self.refresh_progress()
            return result
        current = self._snapshot() or stored
        self._save(replace(current, identity_check_available=False))
        self._audit("identity_check_started", {})
        return result

    def refresh_progress(self) -> None:
        service = self._service()
        stored = self._snapshot()
        if service is None or stored is None or stored.profile is None:
            return
        result = service.verification_progress(
            stored.profile.account_id, stored.account_token
        )
        if isinstance(result, Err):
            return
        current = self._snapshot() or stored
        self._save(
            replace(
                current,
                identity_check_available=result.value.identity_check_available,
                documents_required=result.value.documents_required,
            )
        )


def not_configured_error() -> AccountServiceError:
    return AccountServiceError(
        AccountServiceErrorKind.VALIDATION,
        "account_service_not_configured",
        "The account service is not configured in this app.",
    )
