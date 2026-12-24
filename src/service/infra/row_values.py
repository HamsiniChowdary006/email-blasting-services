from service.infra.db import DatabaseRow


def row_int(row: DatabaseRow, name: str) -> int:
    value = row[name]
    if isinstance(value, int):
        return value
    raise ValueError(f"database column {name} is not an integer")


def row_optional_int(row: DatabaseRow, name: str) -> int | None:
    value = row[name]
    if value is None or isinstance(value, int):
        return value
    raise ValueError(f"database column {name} is not an integer")


def row_text(row: DatabaseRow, name: str) -> str:
    value = row[name]
    if isinstance(value, str):
        return value
    raise ValueError(f"database column {name} is not text")


def row_optional_text(row: DatabaseRow, name: str) -> str | None:
    value = row[name]
    if value is None or value == "":
        return None
    if isinstance(value, str):
        return value
    raise ValueError(f"database column {name} is not text")


def row_flag(row: DatabaseRow, name: str) -> bool:
    return row_int(row, name) != 0


def row_bytes(row: DatabaseRow, name: str) -> bytes:
    value = row[name]
    if isinstance(value, bytes):
        return value
    raise ValueError(f"database column {name} is not bytes")
