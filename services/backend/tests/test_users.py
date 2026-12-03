from collections.abc import Callable
from typing import cast
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, text

from juhacchu.adapters import firebase_identity
from juhacchu.api.app import ApiDeps
from juhacchu.auth.principal import Role
from juhacchu.settings import Settings
from juhacchu.tenants import cli as tenants_cli
from juhacchu.tenants.cli import create_tenant
from juhacchu.testing.fakes import (
    FakeIdentityAdmin,
    FakeTokenVerifier,
    RecordingSummaryStore,
)

MakeTenant = Callable[[str], UUID]
MakeUser = Callable[..., str]


class Ctx:
    def __init__(self, app: FastAPI) -> None:
        self.deps = cast("ApiDeps", app.state.deps)
        self.identity = cast("FakeIdentityAdmin", self.deps.identity)
        self.summaries = cast("RecordingSummaryStore", self.deps.summaries)


@pytest.fixture
def ctx(api_app: FastAPI) -> Ctx:
    return Ctx(api_app)


@pytest.fixture
def tenant_a(make_tenant: MakeTenant) -> UUID:
    return make_tenant("A")


@pytest.fixture
def admin(
    tenant_a: UUID, make_user: MakeUser, verifier: FakeTokenVerifier
) -> tuple[str, dict[str, str]]:
    uid = make_user(tenant_a, "admin")
    return uid, {"Authorization": f"Bearer {verifier.issue(uid, tenant_a, 'admin')}"}


def _invite(
    client: httpx.Client,
    headers: dict[str, str],
    email: str = "k@example.com",
    role: str = "approver",
) -> httpx.Response:
    return client.post(
        "/users/invite",
        json={"email": email, "role": role, "display_name": "課長"},
        headers=headers,
    )


def _rows(engine: Engine, tenant: UUID, email: str) -> list[tuple[str, str, bool]]:
    with engine.connect() as c:
        return [
            (r[0], r[1], r[2])
            for r in c.execute(
                text("SELECT id, role, active FROM users WHERE email = :e AND tenant_id = :t"),
                {"e": email, "t": tenant},
            )
        ]


def test_invite_creates_user_sets_claims_and_member(
    api_client: httpx.Client,
    admin: tuple[str, dict[str, str]],
    ctx: Ctx,
    tenant_a: UUID,
    operator_engine: Engine,
) -> None:
    r = _invite(api_client, admin[1])
    assert r.status_code == 201
    uid = r.json()["uid"]
    assert r.json()["active"] is True
    assert ctx.identity.claims[uid] == (tenant_a, "approver")
    assert ctx.identity.setup_mails == ["k@example.com"]
    member = ctx.summaries.members[(tenant_a, uid)]
    assert member.active is True and member.role == "approver"
    assert _rows(operator_engine, tenant_a, "k@example.com") == [(uid, "approver", True)]


def test_invite_is_idempotent_for_same_email(
    api_client: httpx.Client,
    admin: tuple[str, dict[str, str]],
    operator_engine: Engine,
    tenant_a: UUID,
) -> None:
    uid1 = _invite(api_client, admin[1]).json()["uid"]
    r2 = _invite(api_client, admin[1])
    assert r2.status_code == 201
    assert r2.json()["uid"] == uid1
    assert len(_rows(operator_engine, tenant_a, "k@example.com")) == 1


def test_reinvite_with_new_role_updates_row_claims_and_member(
    api_client: httpx.Client,
    admin: tuple[str, dict[str, str]],
    ctx: Ctx,
    tenant_a: UUID,
    operator_engine: Engine,
) -> None:
    uid = _invite(api_client, admin[1], role="viewer").json()["uid"]
    r = _invite(api_client, admin[1], role="admin")
    assert r.json()["role"] == "admin"
    assert ctx.identity.claims[uid] == (tenant_a, "admin")
    assert ctx.summaries.members[(tenant_a, uid)].role == "admin"
    assert _rows(operator_engine, tenant_a, "k@example.com") == [(uid, "admin", True)]


def test_reinvite_of_deactivated_user_is_rejected(
    api_client: httpx.Client,
    admin: tuple[str, dict[str, str]],
    operator_engine: Engine,
    tenant_a: UUID,
) -> None:
    uid = _invite(api_client, admin[1]).json()["uid"]
    api_client.post(f"/users/{uid}/deactivate", headers=admin[1])
    r = _invite(api_client, admin[1])
    assert r.status_code == 409
    assert r.json()["code"] == "conflict"
    assert r.json()["message"]
    assert _rows(operator_engine, tenant_a, "k@example.com") == [(uid, "approver", False)]


def test_invite_email_already_in_other_tenant_is_rejected_without_touching_claims(
    api_client: httpx.Client,
    admin: tuple[str, dict[str, str]],
    ctx: Ctx,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> None:
    other = make_tenant("B")
    other_uid = make_user(other, "viewer")
    # 同じ Firebase アカウント（uid）を別の会社が先に使っている
    ctx.identity.users["k@example.com"] = other_uid
    ctx.identity.claims[other_uid] = (other, "viewer")
    r = _invite(api_client, admin[1])
    assert r.status_code == 409
    assert ctx.identity.claims[other_uid] == (other, "viewer")
    assert ctx.identity.setup_mails == []


def test_approver_cannot_invite(
    api_client: httpx.Client, auth_headers_approver: dict[str, str]
) -> None:
    assert _invite(api_client, auth_headers_approver).status_code == 403


def test_cannot_deactivate_user_of_other_tenant(
    api_client: httpx.Client,
    admin: tuple[str, dict[str, str]],
    make_tenant: MakeTenant,
    make_user: MakeUser,
    ctx: Ctx,
    operator_engine: Engine,
) -> None:
    other_uid = make_user(make_tenant("B"), "viewer")
    r = api_client.post(f"/users/{other_uid}/deactivate", headers=admin[1])
    assert r.status_code == 404
    assert other_uid not in ctx.identity.disabled
    with operator_engine.connect() as c:
        assert c.execute(
            text("SELECT active FROM users WHERE id = :i"), {"i": other_uid}
        ).scalar_one()


def test_approver_cannot_deactivate(
    api_client: httpx.Client, auth_headers_approver: dict[str, str]
) -> None:
    assert api_client.post("/users/x/deactivate", headers=auth_headers_approver).status_code == 403


def test_deactivate_blocks_api_immediately(
    api_client: httpx.Client,
    admin: tuple[str, dict[str, str]],
    ctx: Ctx,
    tenant_a: UUID,
    make_user: MakeUser,
    verifier: FakeTokenVerifier,
) -> None:
    victim = make_user(tenant_a, "viewer")
    old_token = {"Authorization": f"Bearer {verifier.issue(victim, tenant_a, 'viewer')}"}
    assert api_client.get("/products", headers=old_token).status_code == 200
    r = api_client.post(f"/users/{victim}/deactivate", headers=admin[1])
    assert r.status_code == 200
    assert r.json()["active"] is False
    assert api_client.get("/products", headers=old_token).status_code == 401
    assert victim in ctx.identity.disabled
    assert ctx.summaries.members[(tenant_a, victim)].active is False


def test_deactivate_order_db_then_member_then_identity(
    api_client: httpx.Client,
    admin: tuple[str, dict[str, str]],
    ctx: Ctx,
    tenant_a: UUID,
    make_user: MakeUser,
    verifier: FakeTokenVerifier,
    operator_engine: Engine,
) -> None:
    victim = make_user(tenant_a, "viewer")
    token = {"Authorization": f"Bearer {verifier.issue(victim, tenant_a, 'viewer')}"}
    ctx.summaries.fail = True
    r = api_client.post(f"/users/{victim}/deactivate", headers=admin[1])
    assert r.status_code == 502
    assert r.json()["code"] == "upstream_failure"
    assert r.json()["message"]
    with operator_engine.connect() as c:
        assert not c.execute(
            text("SELECT active FROM users WHERE id = :i"), {"i": victim}
        ).scalar_one()
    assert api_client.get("/products", headers=token).status_code == 401
    assert victim not in ctx.identity.disabled

    ctx.summaries.fail = False
    r = api_client.post(f"/users/{victim}/deactivate", headers=admin[1])
    assert r.status_code == 200
    assert ctx.summaries.members[(tenant_a, victim)].active is False
    assert victim in ctx.identity.disabled


def test_create_tenant_makes_company_first_admin_and_member(operator_engine: Engine) -> None:
    identity = FakeIdentityAdmin()
    summaries = RecordingSummaryStore()
    created = create_tenant(
        operator_engine,
        identity,
        summaries,
        name="株式会社テスト",
        admin_email="boss@example.com",
        admin_display_name="社長",
    )
    tenant_id, uid = created.tenant_id, created.admin_uid
    assert identity.claims[uid] == (tenant_id, "admin")
    assert identity.setup_mails == ["boss@example.com"]
    member = summaries.members[(tenant_id, uid)]
    assert member.active is True and member.role == "admin"
    with operator_engine.connect() as c:
        assert (
            c.execute(text("SELECT name FROM tenants WHERE id = :t"), {"t": tenant_id}).scalar_one()
            == "株式会社テスト"
        )
        row = c.execute(
            text("SELECT tenant_id, role, active, email, display_name FROM users WHERE id = :u"),
            {"u": uid},
        ).one()
    assert tuple(row) == (tenant_id, "admin", True, "boss@example.com", "社長")


def test_cli_create_reports_tenant_and_password_setup_mail(
    db_urls: dict[str, str], monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    identity = FakeIdentityAdmin()
    monkeypatch.setenv("OPERATOR_DATABASE_URL", db_urls["juhacchu_operator"])

    def fake_identity(web_api_key: str) -> FakeIdentityAdmin:
        return identity

    def fake_store(settings: Settings) -> RecordingSummaryStore:
        return RecordingSummaryStore()

    monkeypatch.setattr(firebase_identity, "FirebaseIdentityAdmin", fake_identity)
    monkeypatch.setattr(tenants_cli, "build_summary_store", fake_store)

    code = tenants_cli.main(
        ["create", "--name", "株式会社CLI", "--admin-email", "Boss@Example.com"]
    )

    assert code == 0
    out = capsys.readouterr().out
    assert "tenant_id=" in out and "admin_uid=" in out
    assert "password-setup mail sent to boss@example.com" in out
    assert identity.setup_mails == ["boss@example.com"]


def test_cannot_deactivate_last_active_admin(
    api_client: httpx.Client, admin: tuple[str, dict[str, str]], ctx: Ctx, operator_engine: Engine
) -> None:
    uid, headers = admin
    r = api_client.post(f"/users/{uid}/deactivate", headers=headers)
    assert r.status_code == 409
    assert r.json()["code"] == "last_admin"
    assert r.json()["message"]
    assert uid not in ctx.identity.disabled
    with operator_engine.connect() as c:
        assert c.execute(text("SELECT active FROM users WHERE id = :i"), {"i": uid}).scalar_one()


def test_sole_admin_cannot_demote_self_via_invite(
    api_client: httpx.Client,
    admin: tuple[str, dict[str, str]],
    ctx: Ctx,
    operator_engine: Engine,
    tenant_a: UUID,
) -> None:
    uid, headers = admin
    email = "sole@example.com"
    with operator_engine.begin() as c:
        c.execute(text("UPDATE users SET email = :e WHERE id = :i"), {"e": email, "i": uid})
    r = _invite(api_client, headers, email=email, role="viewer")
    assert r.status_code == 409
    assert r.json()["code"] == "last_admin"
    assert r.json()["message"]
    with operator_engine.connect() as c:
        assert (
            c.execute(text("SELECT role FROM users WHERE id = :i"), {"i": uid}).scalar_one()
            == "admin"
        )
    assert uid not in ctx.identity.claims


def test_admin_can_demote_self_via_invite_when_another_admin_remains(
    api_client: httpx.Client,
    admin: tuple[str, dict[str, str]],
    tenant_a: UUID,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    make_user(tenant_a, "admin")
    uid, headers = admin
    email = "self@example.com"
    with operator_engine.begin() as c:
        c.execute(text("UPDATE users SET email = :e WHERE id = :i"), {"e": email, "i": uid})
    assert _invite(api_client, headers, email=email, role="viewer").status_code == 201


def test_admin_can_deactivate_self_when_another_admin_remains(
    api_client: httpx.Client,
    admin: tuple[str, dict[str, str]],
    ctx: Ctx,
    tenant_a: UUID,
    make_user: MakeUser,
) -> None:
    make_user(tenant_a, "admin")
    uid, headers = admin
    r = api_client.post(f"/users/{uid}/deactivate", headers=headers)
    assert r.status_code == 200
    assert uid in ctx.identity.disabled


def test_inactive_other_admin_does_not_count_as_remaining(
    api_client: httpx.Client,
    admin: tuple[str, dict[str, str]],
    tenant_a: UUID,
    make_user: MakeUser,
) -> None:
    make_user(tenant_a, "admin", active=False)
    assert api_client.post(f"/users/{admin[0]}/deactivate", headers=admin[1]).status_code == 409


def test_invite_request_role_is_validated(
    api_client: httpx.Client, admin: tuple[str, dict[str, str]]
) -> None:
    assert _invite(api_client, admin[1], role="root").status_code == 422


_ = Role
