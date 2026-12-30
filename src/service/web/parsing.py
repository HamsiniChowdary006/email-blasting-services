import base64
import binascii
from typing import Annotated, Mapping

from fastapi import Path as PathParam
from fastapi import Request
from fastapi.responses import JSONResponse

from mailer.domain.errors import Err, Ok, Result
from service.application.types import Failure, FailureKind

MAX_PATH_ID = 9223372036854775807
BoundedId = Annotated[int, PathParam(ge=1, le=MAX_PATH_ID)]
FORBIDDEN_FIELDS = frozenset(
    {
        "recipients",
        "recipient",
        "templates",
        "template",
        "ses_credentials",
        "aws_access_key_id",
        "aws_secret_access_key",
        "smtp_password",
        "campaign",
        "campaigns",
        "contacts",
    }
)

STATUS_BY_KIND = {
    FailureKind.VALIDATION: 422,
    FailureKind.NOT_FOUND: 404,
    FailureKind.CONFLICT: 409,
    FailureKind.UNAUTHORIZED: 401,
    FailureKind.FORBIDDEN: 403,
    FailureKind.RATE_LIMITED: 429,
    FailureKind.INVALID_CODE: 422,
    FailureKind.EXPIRED_CODE: 422,
    FailureKind.DELIVERY_FAILED: 502,
    FailureKind.UNAVAILABLE: 503,
}


def failure_response(failure: Failure) -> JSONResponse:
    body = {"error": failure.code, "message": failure.message}
    return JSONResponse(body, status_code=STATUS_BY_KIND[failure.kind])


async def json_body(
    request: Request, allowed: frozenset[str]
) -> Result[dict[str, object], Failure]:
    try:
        parsed: object = await request.json()
    except (ValueError, RecursionError):
        return Err(Failure(FailureKind.VALIDATION, "bad_json", "Body must be JSON."))
    if not isinstance(parsed, dict):
        return Err(Failure(FailureKind.VALIDATION, "bad_json", "Body must be object."))
    body: dict[str, object] = {}
    for key, value in parsed.items():
        if not isinstance(key, str):
            return Err(Failure(FailureKind.VALIDATION, "bad_json", "Bad field name."))
        body[key] = value
    rejected = rejected_field(body, allowed)
    if rejected is not None:
        return Err(rejected)
    return Ok(body)


def rejected_field(
    body: Mapping[str, object], allowed: frozenset[str]
) -> Failure | None:
    for key in body:
        if key in FORBIDDEN_FIELDS:
            return Failure(
                FailureKind.VALIDATION,
                "forbidden_field",
                f"This service never accepts {key}.",
            )
        if key not in allowed:
            return Failure(
                FailureKind.VALIDATION, "unknown_field", f"Unknown field: {key}."
            )
    return None


def text_field(body: Mapping[str, object], name: str) -> str:
    value = body.get(name)
    return value if isinstance(value, str) else ""


def decode_base64(text: str) -> bytes | None:
    try:
        return base64.b64decode(text, validate=True)
    except (binascii.Error, ValueError):
        return None


def client_ip(request: Request) -> str:
    return request.client.host if request.client is not None else "unknown"


def bearer_token(request: Request) -> str:
    header = request.headers.get("authorization", "")
    prefix = "Bearer "
    return header[len(prefix) :] if header.startswith(prefix) else ""
