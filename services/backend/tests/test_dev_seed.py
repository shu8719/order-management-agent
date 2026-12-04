import pytest
from sqlalchemy import Engine, text

from juhacchu.tenants.dev_seed import DEV_PASSWORD, DEV_TENANT_NAME, seed_dev
from juhacchu.testing.fakes import FakeIdentityAdmin, RecordingSummaryStore


class DevIdentity(FakeIdentityAdmin):
    def __init__(self) -> None:
        super().__init__()
        self.passwords: dict[str, str] = {}

    def set_password(self, uid: str, password: str) -> None:
        self.passwords[uid] = password


def test_seed_dev_is_idempotent(operator_engine: Engine, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FIREBASE_AUTH_EMULATOR_HOST", "127.0.0.1:9099")
    identity, summaries = DevIdentity(), RecordingSummaryStore()
    seed_dev(operator_engine, identity, summaries)
    seed_dev(operator_engine, identity, summaries)

    with operator_engine.connect() as c:
        tenants = (
            c.execute(text("SELECT id FROM tenants WHERE name = :n"), {"n": DEV_TENANT_NAME})
            .scalars()
            .all()
        )
        assert len(tenants) == 1
        t = tenants[0]
        users = dict(
            c.execute(text("SELECT email, role FROM users WHERE tenant_id = :t"), {"t": t}).all()
        )
        customers = c.execute(
            text("SELECT count(*) FROM customers WHERE tenant_id = :t"), {"t": t}
        ).scalar_one()
        products = c.execute(
            text("SELECT count(*) FROM products WHERE tenant_id = :t"), {"t": t}
        ).scalar_one()
        inventory = c.execute(
            text("SELECT count(*) FROM inventory WHERE tenant_id = :t"), {"t": t}
        ).scalar_one()
        inbound = c.execute(
            text("SELECT count(*) FROM inbound_schedules WHERE tenant_id = :t"), {"t": t}
        ).scalar_one()
    assert users == {
        "sato@example.com": "approver",
        "suzuki@example.com": "admin",
        "takahashi@example.com": "viewer",
    }
    assert customers == 10
    assert products == 40
    assert inventory == 28
    assert inbound == 5
    assert set(identity.passwords.values()) == {DEV_PASSWORD}
    assert len(identity.passwords) == 3
    assert {role for _, role in identity.claims.values()} == {"approver", "admin", "viewer"}
    assert all(tid == t for tid, _ in identity.claims.values())
    assert len(summaries.members) == 3
    assert identity.setup_mails == []


def test_seed_dev_refuses_without_auth_emulator(
    operator_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("FIREBASE_AUTH_EMULATOR_HOST", raising=False)
    identity = DevIdentity()
    with pytest.raises(RuntimeError):
        seed_dev(operator_engine, identity, RecordingSummaryStore())
    assert identity.users == {}
