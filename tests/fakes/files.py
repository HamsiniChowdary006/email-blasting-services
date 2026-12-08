from mailer.domain.errors import Err, Ok, Result
from mailer.domain.import_types import ImportFailure, ImportLimits, RawTable


class FakeRecipientFileReader:
    def __init__(self, table: RawTable) -> None:
        self.table = table

    def read(
        self, data: bytes, limits: ImportLimits
    ) -> Result[RawTable, ImportFailure]:
        if len(self.table.rows) > limits.max_rows:
            return Err(ImportFailure.too_many_rows())
        return Ok(self.table)
