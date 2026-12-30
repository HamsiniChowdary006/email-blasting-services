import re
import urllib.parse
import urllib.request
from dataclasses import dataclass
from email.message import Message
from http.cookiejar import CookieJar, DefaultCookiePolicy
from threading import Event, Thread
from urllib.error import HTTPError

import uvicorn
from fastapi import FastAPI

from mailer.domain.transactional import TransactionalMessage
from tests.fakes.web_env import CLIENT_EMAIL, WebEnv

STARTUP_POLLS = 200


@dataclass(frozen=True)
class HttpResponse:
    status: int
    headers: Message
    body: str

    def set_cookie_headers(self) -> list[str]:
        return self.headers.get_all("Set-Cookie") or []

    def cookie_header(self, name: str) -> str:
        for header in self.set_cookie_headers():
            if header.startswith(f"{name}="):
                return header
        return ""


class NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args: object, **_kwargs: object) -> None:
        return None


class HttpClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        policy = DefaultCookiePolicy(secure_protocols=("https", "http"))
        self.jar = CookieJar(policy=policy)
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPCookieProcessor(self.jar), NoRedirectHandler()
        )

    def request(
        self, method: str, path: str, data: dict[str, str] | None = None
    ) -> HttpResponse:
        encoded = urllib.parse.urlencode(data).encode() if data is not None else None
        headers = (
            {"Content-Type": "application/x-www-form-urlencoded"}
            if data is not None
            else {}
        )
        request = urllib.request.Request(
            self.base_url + path, data=encoded, method=method, headers=headers
        )
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as error:
            response = error
        body = response.read().decode()
        return HttpResponse(response.status, response.headers, body)

    def upload(
        self, path: str, filename: str, content: bytes, csrf: str
    ) -> HttpResponse:
        boundary = "----mailer-test-boundary"
        body = (
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="csrf_token"\r\n\r\n'
                f"{csrf}\r\n"
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="file"; '
                f'filename="{filename}"\r\n'
                f"Content-Type: text/csv\r\n\r\n"
            ).encode()
            + content
            + f"\r\n--{boundary}--\r\n".encode()
        )
        request = urllib.request.Request(
            self.base_url + path,
            data=body,
            method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as error:
            response = error
        return HttpResponse(response.status, response.headers, response.read().decode())

    def upload_document(
        self, path: str, csrf: str, document: tuple[str, str, bytes]
    ) -> HttpResponse:
        kind, filename, content = document
        boundary = "----mailer-test-boundary"
        body = (
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="csrf_token"\r\n\r\n'
                f"{csrf}\r\n"
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="kind"\r\n\r\n'
                f"{kind}\r\n"
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="document"; '
                f'filename="{filename}"\r\n'
                f"Content-Type: application/pdf\r\n\r\n"
            ).encode()
            + content
            + f"\r\n--{boundary}--\r\n".encode()
        )
        request = urllib.request.Request(
            self.base_url + path,
            data=body,
            method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as error:
            response = error
        return HttpResponse(response.status, response.headers, response.read().decode())

    def upload_backup(
        self, path: str, content: bytes, passphrase: str, csrf: str
    ) -> HttpResponse:
        boundary = "----mailer-test-boundary"
        body = (
            (
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="csrf_token"\r\n\r\n'
                f"{csrf}\r\n"
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="passphrase"\r\n\r\n'
                f"{passphrase}\r\n"
                f"--{boundary}\r\n"
                f'Content-Disposition: form-data; name="backup_file"; '
                f'filename="claims-mailer-backup.json"\r\n'
                f"Content-Type: application/json\r\n\r\n"
            ).encode()
            + content
            + f"\r\n--{boundary}--\r\n".encode()
        )
        request = urllib.request.Request(
            self.base_url + path,
            data=body,
            method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        try:
            response = self.opener.open(request, timeout=5)
        except HTTPError as error:
            response = error
        return HttpResponse(response.status, response.headers, response.read().decode())

    def cookie_value(self, name: str) -> str:
        for cookie in self.jar:
            if cookie.name == name:
                return cookie.value or ""
        return ""


class RunningServer:
    def __init__(self, app: FastAPI) -> None:
        config = uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning")
        self.server = uvicorn.Server(config)
        self.thread = Thread(target=self.server.run, daemon=True)
        self.client: HttpClient | None = None

    def __enter__(self) -> HttpClient:
        self.thread.start()
        for _ in range(STARTUP_POLLS):
            if self.server.started:
                break
            Event().wait(0.01)
        assert self.server.started
        port = self.server.servers[0].sockets[0].getsockname()[1]
        self.client = HttpClient(f"http://127.0.0.1:{port}")
        return self.client

    def __exit__(self, *_args: object) -> None:
        self.server.should_exit = True
        self.thread.join(5)


def csrf_token(body: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', body)
    assert match is not None
    return match.group(1)


def latest_code(env: WebEnv) -> str:
    message = env.gateway.messages[-1]
    assert isinstance(message, TransactionalMessage)
    match = re.search(r"\b(\d{6})\b", message.text_body)
    assert match is not None
    return match.group(1)


def login(client: HttpClient, env: WebEnv) -> HttpResponse:
    page = client.request("GET", "/login")
    token = csrf_token(page.body)
    client.request("POST", "/login", {"email": CLIENT_EMAIL, "csrf_token": token})
    return client.request(
        "POST",
        "/login/verify",
        {"email": CLIENT_EMAIL, "code": latest_code(env), "csrf_token": token},
    )
