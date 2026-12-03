from collections import deque
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import cast
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from testcontainers.community.postgres import PostgresContainer

from juhacchu.api.app import ApiDeps, create_api
from juhacchu.auth.principal import Role
from juhacchu.db.engine import make_engine, tenant_session
from juhacchu.db.models import Order
from juhacchu.pipeline.runner import CrashPoint, RunOutcome, run_stage
from juhacchu.pipeline.stages import Stage
from juhacchu.pipeline.sweeper import SweepReport, sweep
from juhacchu.settings import Settings
from juhacchu.testing.fakes import (
    FakeIdentityAdmin,
    FakeTokenVerifier,
    FixedClock,
    InMemoryBlobStore,
    RecordedTask,
    RecordingSummaryStore,
    RecordingTaskQueue,
    SimulatedCrash,
)
from juhacchu.worker.app import WorkerDeps, create_worker

BACKEND = Path(__file__).resolve().parents[1]
PG_IMAGE = "pgvector/pgvector:pg17"
DB_NAME = "juhacchu"
# テスト用の DB ユーザー。本番は infra/deploy/setup.sh が作る（マイグレーションでは作らない）。
ROLE_PASSWORDS = {
    "juhacchu_migrator": "migrator-pw",
    "juhacchu_app": "app-pw",
    "juhacchu_operator": "operator-pw",
}


# ---- DB（コンテナはセッションで1回だけ起動する） ----


@pytest.fixture(scope="session")
def db_urls() -> Iterator[dict[str, str]]:
    with PostgresContainer(PG_IMAGE, driver="psycopg") as pg:
        admin = make_engine(pg.get_connection_url())
        with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            for stmt in (
                "CREATE ROLE juhacchu_migrator LOGIN NOBYPASSRLS PASSWORD 'migrator-pw'",
                "CREATE ROLE juhacchu_app LOGIN NOBYPASSRLS PASSWORD 'app-pw'",
                "CREATE ROLE juhacchu_operator LOGIN BYPASSRLS PASSWORD 'operator-pw'",
                f"CREATE DATABASE {DB_NAME} OWNER juhacchu_migrator",
            ):
                c.execute(text(stmt))
        admin.dispose()
        # vector 拡張は特権ユーザーが先に作る（juhacchu_migrator には作れない）
        privileged = make_engine(pg.get_connection_url().rsplit("/", 1)[0] + f"/{DB_NAME}")
        with privileged.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
            c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        privileged.dispose()
        host, port = pg.get_container_host_ip(), pg.get_exposed_port(5432)
        urls = {
            role: f"postgresql+psycopg://{role}:{pw}@{host}:{port}/{DB_NAME}"
            for role, pw in ROLE_PASSWORDS.items()
        }
        cfg = Config(str(BACKEND / "alembic.ini"))
        cfg.set_main_option("sqlalchemy.url", urls["juhacchu_migrator"])
        command.upgrade(cfg, "head")
        # コンテナの特権ユーザー（役割を作るテストだけが使う。juhacchu の役割ではない）
        urls["postgres"] = pg.get_connection_url().rsplit("/", 1)[0] + f"/{DB_NAME}"
        yield urls


@pytest.fixture(scope="session")
def app_engine(db_urls: dict[str, str]) -> Iterator[Engine]:
    engine = make_engine(db_urls["juhacchu_app"])
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def operator_engine(db_urls: dict[str, str]) -> Iterator[Engine]:
    engine = make_engine(db_urls["juhacchu_operator"])
    yield engine
    engine.dispose()


@pytest.fixture(scope="session")
def migrator_engine(db_urls: dict[str, str]) -> Iterator[Engine]:
    engine = make_engine(db_urls["juhacchu_migrator"])
    yield engine
    engine.dispose()


# ---- テストデータ（運営者のユーザーで作る。テストごとに新しい会社を作るので後片付けは不要） ----

MakeTenant = Callable[[str], UUID]
MakeOrder = Callable[[UUID], UUID]
MakeUser = Callable[..., str]


@pytest.fixture
def make_tenant(operator_engine: Engine) -> MakeTenant:
    def make(name: str) -> UUID:
        with operator_engine.begin() as c:
            return c.execute(
                text("INSERT INTO tenants (name) VALUES (:name) RETURNING id"), {"name": name}
            ).scalar_one()

    return make


@pytest.fixture
def make_order(operator_engine: Engine) -> MakeOrder:
    def make(tenant_id: UUID) -> UUID:
        with operator_engine.begin() as c:
            receipt_no = c.execute(
                text(
                    "UPDATE tenants SET next_receipt_no = next_receipt_no + 1"
                    " WHERE id = :t RETURNING next_receipt_no - 1"
                ),
                {"t": tenant_id},
            ).scalar_one()
            document_id = c.execute(
                text(
                    "INSERT INTO documents"
                    " (tenant_id, source, storage_path, content_type, page_count, sha256)"
                    " VALUES (:t, 'upload', 'x', 'application/pdf', 1, :sha) RETURNING id"
                ),
                {"t": tenant_id, "sha": uuid4().hex},
            ).scalar_one()
            return c.execute(
                text(
                    "INSERT INTO orders (tenant_id, receipt_no, document_id, stage, status)"
                    " VALUES (:t, :r, :d, 'intake', 'queued') RETURNING id"
                ),
                {"t": tenant_id, "r": receipt_no, "d": document_id},
            ).scalar_one()

    return make


@pytest.fixture
def make_user(operator_engine: Engine) -> MakeUser:
    def make(tenant_id: UUID, role: Role, *, active: bool = True, uid: str | None = None) -> str:
        uid = uid or f"u-{uuid4().hex[:12]}"
        with operator_engine.begin() as c:
            c.execute(
                text(
                    "INSERT INTO users (id, tenant_id, email, role, display_name, active)"
                    " VALUES (:id, :t, :email, :role, :name, :active)"
                ),
                {
                    "id": uid,
                    "t": tenant_id,
                    "email": f"{uid}@example.com",
                    "role": role,
                    "name": uid,
                    "active": active,
                },
            )
        return uid

    return make


# ---- 認証 ----


@pytest.fixture
def verifier() -> FakeTokenVerifier:
    return FakeTokenVerifier()


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


AuthHeaders = Callable[[Role], dict[str, str]]


@pytest.fixture
def auth_headers(
    verifier: FakeTokenVerifier, make_tenant: MakeTenant, make_user: MakeUser
) -> AuthHeaders:
    """新しい会社に、指定の役割の有効な利用者を作り、そのトークンのヘッダを返す。"""

    def make(role: Role) -> dict[str, str]:
        tenant = make_tenant(f"tenant-{role}")
        uid = make_user(tenant, role)
        return bearer(verifier.issue(uid, tenant, role))

    return make


@pytest.fixture
def auth_headers_approver(auth_headers: AuthHeaders) -> dict[str, str]:
    return auth_headers("approver")


# ---- アプリ ----


@pytest.fixture
def settings() -> Settings:
    return Settings(environment="prod")


@pytest.fixture
def api_app(settings: Settings, app_engine: Engine, verifier: FakeTokenVerifier) -> FastAPI:
    deps = ApiDeps(
        engine=app_engine,
        blobs=InMemoryBlobStore(),
        tasks=RecordingTaskQueue(),
        summaries=RecordingSummaryStore(),
        identity=FakeIdentityAdmin(),
        clock=FixedClock(),
        verifier=verifier,
        settings=settings,
    )
    return create_api(deps)


@pytest.fixture
def api_client(api_app: FastAPI) -> Iterator[TestClient]:
    with TestClient(api_app) as client:
        yield client


@pytest.fixture
def worker_client(settings: Settings) -> Iterator[TestClient]:
    deps = WorkerDeps(
        engine=None,
        blobs=InMemoryBlobStore(),
        tasks=RecordingTaskQueue(),
        summaries=RecordingSummaryStore(),
        clock=FixedClock(),
        settings=settings,
    )
    with TestClient(create_worker(deps)) as client:
        yield client


# ---- world: 1つの会社・fake のポート・FixedClock・本物の PostgreSQL をまとめた舞台 ----

ORDER_PDF = (BACKEND / "tests" / "fixtures" / "order.pdf").read_bytes()
_RETRY_LATER = {"busy", "retry"}


class World:
    """api（アップロード）と worker（段階・見回り）が、同じ fake の Cloud Tasks・Firestore・
    時計を共有する。Cloud Tasks の配信は `deliver_next` で1件ずつ手で回す。

    - busy・retry（503）の配信は、Cloud Tasks の再試行として後ろに並べ直す。
    - `SimulatedCrash` で落ちた配信は失われたものとして扱う（最悪の場合: Cloud Tasks が
      再試行を使い切った）。再開は見回りだけで起きる必要がある。
    - DB は他のテストと共有するので、見回りは他社の行も送る。他社宛ての task は配らずに捨てる。
    """

    def __init__(
        self,
        *,
        api: TestClient,
        headers: dict[str, str],
        tenant_id: UUID,
        uid: str,
        deps: WorkerDeps,
        operator_engine: Engine,
    ) -> None:
        self._api = api
        self._headers = headers
        self.tenant_id = tenant_id
        self.uid = uid  # api を呼ぶ approver（表示名も uid）
        self.deps = deps
        self._operator = operator_engine
        self.queue = cast("RecordingTaskQueue", deps.tasks)
        self.summaries = cast("RecordingSummaryStore", deps.summaries)
        self.clock = cast("FixedClock", deps.clock)
        self._order_id: UUID | None = None
        self._cursor = 0  # queue.tasks のうち配信を始めた数
        self._retries: deque[tuple[RecordedTask, int]] = deque()

    @property
    def order_id(self) -> UUID:
        assert self._order_id is not None, "call upload() first"
        return self._order_id

    def upload(self, data: bytes = ORDER_PDF) -> UUID:
        r = self._api.post(
            "/documents",
            files={"file": ("order.pdf", data, "application/pdf")},
            headers=self._headers,
        )
        assert r.status_code == 201, r.text
        self._order_id = UUID(r.json()["order_id"])
        return self._order_id

    def post(self, path: str, json: object = None):  # TestClient の Response（httpx2）
        """approver として api を呼ぶ。"""
        return self._api.post(path, json=json, headers=self._headers)

    def get(self, path: str):  # TestClient の Response（httpx2）
        """approver として api を読む。"""
        return self._api.get(path, headers=self._headers)

    def _take_next(self) -> tuple[RecordedTask, int] | None:
        while self._cursor < len(self.queue.tasks):
            task = self.queue.tasks[self._cursor]
            self._cursor += 1
            if task.payload.get("tenant_id") == str(self.tenant_id):
                return task, 0
        return self._retries.popleft() if self._retries else None

    def drop_pending(self) -> None:
        """届いていない task を配らずに捨てる。

        受け取られないまま Cloud Tasks が再試行を使い切った状態（worker の障害など）。
        """
        self._cursor = len(self.queue.tasks)
        self._retries.clear()

    def has_pending(self) -> bool:
        own = str(self.tenant_id)
        rest = self.queue.tasks[self._cursor :]
        return bool(self._retries) or any(t.payload.get("tenant_id") == own for t in rest)

    def deliver_next(self, crash_at: CrashPoint | None = None) -> RunOutcome:
        nxt = self._take_next()
        assert nxt is not None, "no task to deliver"
        task, retry_count = nxt
        payload = task.payload
        stage = Stage(str(payload["stage"]))
        assert task.url_path == f"/internal/tasks/{stage}"

        def hook(point: CrashPoint) -> None:
            if point == crash_at:
                raise SimulatedCrash(point)

        outcome = run_stage(
            self.deps,
            tenant_id=UUID(str(payload["tenant_id"])),
            order_id=UUID(str(payload["order_id"])),
            stage=stage,
            retry_count=retry_count,
            max_attempts=self.deps.settings.max_task_attempts,
            crash=hook,
        )
        if outcome in _RETRY_LATER:
            self._retries.append((task, retry_count + 1))
        return outcome

    def sweep(self) -> SweepReport:
        return sweep(self.deps, self.clock.now())

    def redeliver_and_sweep_until_idle(self, max_rounds: int = 200) -> None:
        for _ in range(max_rounds):
            self.clock.advance(1)
            if self.has_pending():
                self.deliver_next()
                continue
            self.sweep()
            if not self.has_pending():
                return
        raise AssertionError("pipeline did not become idle")

    def order(self) -> Order:
        engine = self.deps.engine
        assert engine is not None
        with tenant_session(engine, self.tenant_id) as s:
            found = s.get(Order, self.order_id)
            assert found is not None
            return found

    def committed_count_per_stage(self) -> dict[str, int]:
        with self._operator.connect() as c:
            rows = c.execute(
                text(
                    "SELECT stage, count(*) FROM stage_runs"
                    " WHERE order_id = :o AND outcome = 'committed' GROUP BY stage"
                ),
                {"o": self.order_id},
            ).all()
        return {str(stage): int(n) for stage, n in rows}


@pytest.fixture
def world(
    settings: Settings,
    app_engine: Engine,
    operator_engine: Engine,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
) -> Iterator[World]:
    tenant = make_tenant("world")
    role: Role = "approver"
    uid = make_user(tenant, role)
    headers = bearer(verifier.issue(uid, tenant, role))
    queue, summaries, clock = RecordingTaskQueue(), RecordingSummaryStore(), FixedClock()
    blobs = InMemoryBlobStore()
    api_deps = ApiDeps(
        engine=app_engine,
        blobs=blobs,
        tasks=queue,
        summaries=summaries,
        identity=FakeIdentityAdmin(),
        clock=clock,
        verifier=verifier,
        settings=settings,
    )
    worker_deps = WorkerDeps(
        engine=app_engine,
        blobs=blobs,
        tasks=queue,
        summaries=summaries,
        clock=clock,
        settings=settings,
    )
    with TestClient(create_api(api_deps)) as api:
        yield World(
            api=api,
            headers=headers,
            tenant_id=tenant,
            uid=uid,
            deps=worker_deps,
            operator_engine=operator_engine,
        )
