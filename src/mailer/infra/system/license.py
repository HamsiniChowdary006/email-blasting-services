from mailer.domain.ports import AppStateRepository, LicenseProvider, LicenseStatus


class DbLicenseProvider:
    def __init__(self, app_state: AppStateRepository) -> None:
        self.app_state = app_state

    def status(self) -> LicenseStatus:
        return self.app_state.get().license_status

    def allows_sending_from(self, domain: str) -> bool:
        return self.status() is LicenseStatus.ACTIVE


class GatedLicenseProvider:
    def __init__(self, local: LicenseProvider, account_gate: LicenseProvider) -> None:
        self._local = local
        self._account_gate = account_gate

    def status(self) -> LicenseStatus:
        if self._local.status() is LicenseStatus.SUSPENDED:
            return LicenseStatus.SUSPENDED
        return self._account_gate.status()

    def allows_sending_from(self, domain: str) -> bool:
        return self._local.allows_sending_from(
            domain
        ) and self._account_gate.allows_sending_from(domain)
