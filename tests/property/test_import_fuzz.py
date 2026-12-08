from hypothesis import given, settings
from hypothesis import strategies as st
from tests.fakes.repositories import FakeSuppressionRepository

from mailer.application.importing import import_recipients
from mailer.domain.errors import Err, Ok
from mailer.domain.import_types import ImportLimits, ImportRequest
from mailer.domain.ports import RecipientFileReaders
from mailer.infra.files.csv_reader import CsvRecipientReader
from mailer.infra.files.xlsx_reader import XlsxRecipientReader

LIMITS = ImportLimits()


@given(data=st.binary(max_size=2048))
@settings(max_examples=60)
def test_csv_reader_never_raises_on_arbitrary_bytes(data: bytes) -> None:
    result = CsvRecipientReader().read(data, LIMITS)
    assert isinstance(result, (Ok, Err))


@given(data=st.binary(max_size=2048))
@settings(max_examples=40)
def test_xlsx_reader_never_raises_on_arbitrary_bytes(data: bytes) -> None:
    result = XlsxRecipientReader().read(data, LIMITS)
    assert isinstance(result, (Ok, Err))


email_text = st.one_of(
    st.emails(),
    st.text(max_size=30),
    st.just(""),
    st.just("dup@example.com"),
)


@given(emails=st.lists(email_text, max_size=40))
@settings(max_examples=60)
def test_import_invariants_hold_for_arbitrary_rows(emails: list[str]) -> None:
    lines = ["email,first_name,list_type"]
    lines.extend(
        f"{email},Name,cold"
        for email in emails
        if "," not in email and '"' not in email and email.isprintable()
    )
    readers = RecipientFileReaders(CsvRecipientReader(), XlsxRecipientReader())
    request = ImportRequest("list.csv", "\n".join(lines).encode("utf-8"), LIMITS)
    result = import_recipients(request, readers, FakeSuppressionRepository())
    assert isinstance(result, Ok)
    kept = [row.email.value for row in result.value.kept]
    assert len(kept) == len(set(kept))
    assert len(kept) <= LIMITS.max_valid_rows
    assert len(result.value.kept) + len(result.value.skipped) == result.value.total_rows
