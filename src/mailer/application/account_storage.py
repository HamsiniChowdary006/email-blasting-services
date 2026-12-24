from mailer.application.account_state import (
    StoredAccount,
    stored_from_grant,
    stored_from_secret_values,
    stored_secret_values,
)
from mailer.domain.account import ALL_ACCOUNT_SECRET_NAMES, AccountGrant
from mailer.domain.ports import SecretStore
from mailer.domain.user_config import SecretValue


class AccountStorage:
    def __init__(self, secret_store: SecretStore) -> None:
        self._secret_store = secret_store

    def snapshot(self) -> StoredAccount | None:
        values = {}
        for name in ALL_ACCOUNT_SECRET_NAMES:
            raw = self._secret_store.get(name)
            if raw is not None:
                values[name] = raw.value
        return stored_from_secret_values(values)

    def has_stored_account(self) -> bool:
        return any(
            self._secret_store.get(name) is not None
            for name in ALL_ACCOUNT_SECRET_NAMES
        )

    def store_grant(self, grant: AccountGrant) -> None:
        previous = self.snapshot() or StoredAccount()
        self.save(stored_from_grant(previous, grant))

    def save(self, stored: StoredAccount) -> None:
        values = stored_secret_values(stored)
        for name in ALL_ACCOUNT_SECRET_NAMES:
            value = values.get(name)
            if value is None:
                self._secret_store.delete(name)
            else:
                self._secret_store.set(name, SecretValue(value))

    def clear(self) -> None:
        for name in ALL_ACCOUNT_SECRET_NAMES:
            self._secret_store.delete(name)
