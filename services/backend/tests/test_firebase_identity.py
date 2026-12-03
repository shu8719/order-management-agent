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


def test_set_password_refuses_without_auth_emulator(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FIREBASE_AUTH_EMULATOR_HOST", raising=False)
    with pytest.raises(RuntimeError):
        _admin(httpx.MockTransport(lambda r: httpx.Response(200))).set_password("uid", "pw")


def _fake_get_user(email: str) -> object:
    return type("U", (), {"uid": "uid-1"})()


def test_send_password_setup_skips_http_under_emulator(monkeypatch: pytest.MonkeyPatch) -> None:
    import juhacchu.adapters.firebase_identity as mod

    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    monkeypatch.setattr(mod.FirebaseIdentityAdmin, "_ensure_app", staticmethod(lambda: None))
    monkeypatch.setattr(mod.auth, "get_user_by_email", _fake_get_user)

    def no_http(request: httpx.Request) -> httpx.Response:
        raise AssertionError("must not call the network")

    _admin(httpx.MockTransport(no_http)).send_password_setup("a@example.com")
