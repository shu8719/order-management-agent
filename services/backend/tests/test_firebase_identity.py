import json

import httpx
import pytest

from juhacchu.adapters.firebase_identity import SEND_OOB_CODE_URL, FirebaseIdentityAdmin


def _admin(handler: httpx.MockTransport, key: str = "web-key") -> FirebaseIdentityAdmin:
    return FirebaseIdentityAdmin(key, httpx.Client(transport=handler))


def test_send_password_setup_posts_password_reset_request() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"email": "a@example.com"})

    _admin(httpx.MockTransport(handler)).send_password_setup("a@example.com")
    (req,) = seen
    assert req.method == "POST"
    assert str(req.url.copy_with(query=None)) == SEND_OOB_CODE_URL
    assert json.loads(req.content) == {"requestType": "PASSWORD_RESET", "email": "a@example.com"}


def test_send_password_setup_raises_on_non_2xx() -> None:
    transport = httpx.MockTransport(
        lambda r: httpx.Response(400, json={"error": "EMAIL_NOT_FOUND"})
    )
    with pytest.raises(httpx.HTTPStatusError):
        _admin(transport).send_password_setup("a@example.com")


def test_send_password_setup_requires_api_key() -> None:
    transport = httpx.MockTransport(lambda r: httpx.Response(200))
    with pytest.raises(RuntimeError):
        _admin(transport, key="").send_password_setup("a@example.com")


def test_send_oob_code_sends_key_in_header() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={})

    _admin(httpx.MockTransport(handler)).send_password_setup("a@example.com")
    (req,) = seen
    assert "key=" not in str(req.url)
    assert req.url.query == b""
    assert req.headers["X-Goog-Api-Key"] == "web-key"
