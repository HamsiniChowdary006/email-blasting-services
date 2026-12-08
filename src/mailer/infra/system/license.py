from mailer.domain.ports import AppStateRepository, LicenseStatus


class DbLicenseProvider:
    def __init__(self, app_state: AppStateRepository) -> None:
        self.app_state = app_state

    def status(self) -> LicenseStatus:
        return self.app_state.get().license_status
