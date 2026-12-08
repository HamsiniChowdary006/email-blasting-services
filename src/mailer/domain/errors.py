from dataclasses import dataclass
from enum import Enum
from typing import Generic, TypeAlias, TypeVar

Value = TypeVar("Value")
Error = TypeVar("Error")


@dataclass(frozen=True)
class Ok(Generic[Value]):
    value: Value


@dataclass(frozen=True)
class Err(Generic[Error]):
    error: Error


Result: TypeAlias = Ok[Value] | Err[Error]


class ErrorClass(Enum):
    TRANSIENT = "transient"
    PERMANENT = "permanent"
    CONFIGURATION = "configuration"


@dataclass(frozen=True)
class SendError:
    kind: ErrorClass
    code: str
    message: str


class ProgrammerError(Exception):
    pass


class IllegalTransition(ProgrammerError):
    pass
