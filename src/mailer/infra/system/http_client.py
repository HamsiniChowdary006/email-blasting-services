import urllib.request
from typing import Mapping

USER_AGENT = "ClaimsMailer/0.1.0"


def http_request(
    url: str,
    *,
    data: bytes | None = None,
    method: str | None = None,
    headers: Mapping[str, str] | None = None,
) -> urllib.request.Request:
    merged = {"Accept": "application/json", **(headers or {})}
    merged["User-Agent"] = USER_AGENT
    return urllib.request.Request(url, data=data, method=method, headers=merged)
