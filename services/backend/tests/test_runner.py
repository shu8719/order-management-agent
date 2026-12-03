import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, Row, text
from sqlalchemy.orm import Session

from juhacchu.auth.principal import Role
from juhacchu.db.models import Order
from juhacchu.pipeline.handlers import (
    PASSTHROUGH_HANDLERS,
    StageContext,
    StageHandler,
    StageResult,
    StageUsage,
)
from juhacchu.pipeline.runner import (
    MAX_STAGE_ATTEMPTS,
    AlreadyDone,
    AttemptCapExceeded,
    Busy,
    Claimed,
    NotFound,
    claim,
    commit_result,
    run_stage,
)
from juhacchu.pipeline.stages import LEASE_SECONDS, NEXT_STAGE, Stage
from juhacchu.pipeline.sweeper import STALE_QUEUED_SECONDS, sweep
from juhacchu.settings import Settings
from juhacchu.testing.fakes import (
    FakeTokenVerifier,
    FixedClock,
    InMemoryBlobStore,
    RecordingSummaryStore,
    RecordingTaskQueue,
    SimulatedCrash,
)
from juhacchu.worker.app import WorkerDeps, create_worker

PDF = (Path(__file__).parent / "fixtures" / "order.pdf").read_bytes()
WORK_STAGES = list(NEXT_STAGE)  # intake .. reply
MakeTenant = Callable[[str], UUID]
MakeUser = Callable[..., str]


@dataclass(frozen=True)
class Ord:
    tenant_id: UUID
    order_id: UUID


def passthrough() -> StageResult:
    return StageResult(output={}, review_reasons=[], progress_text=None)


# ---- fixtures ----


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock()


@pytest.fixture
def deps(app_engine: Engine, settings: Settings, clock: FixedClock) -> WorkerDeps:
    return WorkerDeps(
        engine=app_engine,
        blobs=InMemoryBlobStore(),
        tasks=RecordingTaskQueue(),
        summaries=RecordingSummaryStore(),
        clock=clock,
        settings=settings,
    )


@pytest.fixture
def uploaded_order(
    api_client: httpx.Client,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    verifier: FakeTokenVerifier,
) -> Ord:
    """POST /documents で作った注文（intake・queued・version 1、outbox に intake の task）。"""
    tenant = make_tenant("runner")
    role: Role = "approver"
    token = verifier.issue(make_user(tenant, role), tenant, role)
    r = api_client.post(
        "/documents",
        files={"file": ("o.pdf", PDF, "application/pdf")},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert r.status_code == 201
    return Ord(tenant, UUID(r.json()["order_id"]))


class Db:
    """運営者のユーザー（RLS を迂回）で中身を確かめる。"""

    def __init__(self, engine: Engine) -> None:
        self.engine = engine

    def order(self, o: Ord) -> Row[Any]:
        with self.engine.connect() as c:
            return c.execute(
                text(
                    "SELECT stage, status, version, lease_until, review_reasons, ever_flagged"
                    " FROM orders WHERE id = :i"
                ),
                {"i": o.order_id},
            ).one()

    def runs(self, o: Ord, stage: str | None = None) -> list[Row[Any]]:
        with self.engine.connect() as c:
            return list(
                c.execute(
                    text(
                        "SELECT stage, attempt, outcome, output, error, finished_at"
                        " FROM stage_runs WHERE order_id = :i"
                        " AND (CAST(:s AS text) IS NULL OR stage = :s)"
                        " ORDER BY started_at, attempt"
                    ),
                    {"i": o.order_id, "s": stage},
                ).all()
            )

    def committed_stages(self, o: Ord) -> list[str]:
        return [r.stage for r in self.runs(o) if r.outcome == "committed"]

    def outbox(self, o: Ord, kind: str | None = None) -> list[Row[Any]]:
        with self.engine.connect() as c:
            return list(
                c.execute(
                    text(
                        "SELECT id, kind, stage, attempt, task_name, payload FROM outbox"
                        " WHERE order_id = :i AND (CAST(:k AS text) IS NULL OR kind = :k)"
                        " ORDER BY created_at, id"
                    ),
                    {"i": o.order_id, "k": kind},
                ).all()
            )


@pytest.fixture
def db(operator_engine: Engine) -> Db:
    return Db(operator_engine)


RunAll = Callable[[Ord], None]


@pytest.fixture
def run_all(deps: WorkerDeps, db: Db, clock: FixedClock) -> RunAll:
    """outbox の task を作られた順に run_stage へ渡す（Cloud Tasks の代わり）。"""

    def run(o: Ord) -> None:
        seen: set[UUID] = set()
        for _ in range(20):
            pending = [r for r in db.outbox(o, "task") if r.id not in seen]
            if not pending:
                return
            for r in pending:
                seen.add(r.id)
                clock.advance(1)
                run_stage(
                    deps,
                    tenant_id=o.tenant_id,
                    order_id=o.order_id,
                    stage=Stage(r.stage),
                    retry_count=0,
                    max_attempts=5,
                )
        raise AssertionError("pipeline did not settle")

    return run


def with_handler(deps: WorkerDeps, stage: Stage, handler: StageHandler) -> WorkerDeps:
    handlers: Mapping[Stage, StageHandler] = {**deps.handlers, stage: handler}
    return replace(deps, handlers=handlers)


def crash_at(point: str) -> Callable[[str], None]:
    def hook(p: str) -> None:
        if p == point:
            raise SimulatedCrash(p)

    return hook


def run(deps: WorkerDeps, o: Ord, stage: Stage, **kw: Any) -> str:
    kw.setdefault("retry_count", 0)
    kw.setdefault("max_attempts", 5)
    return run_stage(deps, tenant_id=o.tenant_id, order_id=o.order_id, stage=stage, **kw)


# ---- tests ----


def test_passthrough_pipeline_reaches_awaiting_approval(
    run_all: RunAll, uploaded_order: Ord, db: Db
) -> None:
    run_all(uploaded_order)
    o = db.order(uploaded_order)
    assert (o.stage, o.status) == ("done", "awaiting_approval")
    assert o.lease_until is None
    assert db.committed_stages(uploaded_order) == [
        "intake",
        "extraction",
        "matching",
        "allocation",
        "reply",
    ]
    tasks = [(r.stage, r.attempt, r.task_name) for r in db.outbox(uploaded_order, "task")]
    oid = uploaded_order.order_id
    assert tasks == [(s, 1, f"{oid}-{s}-1") for s in WORK_STAGES]  # done の task はない
    messages = [str(r.payload["message"]) for r in db.outbox(uploaded_order, "activity")]
    works = ["受付", "読取", "照合", "在庫の確認", "回答の作成"]
    assert [m.split(" ", 1)[1] for m in messages] == ["を受信しました"] + [
        f"の{w}を{v}" for w in works for v in ("始めました", "終えました")
    ]


def test_redelivery_after_commit_is_already_done(
    deps: WorkerDeps, uploaded_order: Ord, db: Db
) -> None:
    with pytest.raises(SimulatedCrash):
        run(deps, uploaded_order, Stage.intake, crash=crash_at("after_commit"))
    o = db.order(uploaded_order)
    assert (o.stage, o.status) == ("extraction", "queued")

    assert run(deps, uploaded_order, Stage.intake) == "already_done"
    assert [(r.attempt, r.outcome) for r in db.runs(uploaded_order, "intake")] == [(1, "committed")]
    assert len(db.outbox(uploaded_order, "task")) == 2  # intake と extraction の1件ずつ


def test_busy_when_lease_not_expired(
    deps: WorkerDeps, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    with pytest.raises(SimulatedCrash):
        run(deps, uploaded_order, Stage.intake, crash=crash_at("after_claim"))
    clock.advance(LEASE_SECONDS[Stage.intake])  # ちょうど期限: まだ期限内
    assert run(deps, uploaded_order, Stage.intake) == "busy"
    o = db.order(uploaded_order)
    assert (o.stage, o.status) == ("intake", "processing")
    assert [r.attempt for r in db.runs(uploaded_order)] == [1]


def test_lease_expired_processing_is_taken_over(
    deps: WorkerDeps, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    with pytest.raises(SimulatedCrash):
        run(deps, uploaded_order, Stage.intake, crash=crash_at("after_claim"))
    clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    assert run(deps, uploaded_order, Stage.intake) == "committed"
    assert [(r.attempt, r.outcome) for r in db.runs(uploaded_order, "intake")] == [
        (1, "discarded"),  # 引き継いだときに捨てる
        (2, "committed"),
    ]
    # 引き継いだ試行（intake の 2）と次の段階の最初の task の名前は重ならない
    names = [r.task_name for r in db.outbox(uploaded_order, "task")]
    oid = uploaded_order.order_id
    assert names == [f"{oid}-intake-1", f"{oid}-extraction-1"]


def test_stale_attempt_result_is_discarded(
    app_engine: Engine, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    t, oid = uploaded_order.tenant_id, uploaded_order.order_id
    assert claim(app_engine, t, oid, Stage.intake, clock.now()) == Claimed(1)
    clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    assert claim(app_engine, t, oid, Stage.intake, clock.now()) == Claimed(2)
    old = StageContext(t, oid, Stage.intake, 1)
    new = StageContext(t, oid, Stage.intake, 2)

    def result(who: int) -> StageResult:
        return StageResult(output={"who": who}, review_reasons=[], progress_text=None)

    # 古い試行が先に書こうとしても、最新の試行ではないので捨てる
    assert commit_result(app_engine, old, result(1), clock.now()) == "discarded"
    assert commit_result(app_engine, new, result(2), clock.now()) == "committed"
    # 段階が進んだ後の古い試行も捨てる（すでに discarded の行のまま）
    assert commit_result(app_engine, old, result(1), clock.now()) == "discarded"

    runs = db.runs(uploaded_order, "intake")
    assert [(r.attempt, r.outcome) for r in runs] == [(1, "discarded"), (2, "committed")]
    assert runs[1].output == {"who": 2}
    assert (db.order(uploaded_order).stage, db.order(uploaded_order).status) == (
        "extraction",
        "queued",
    )
    assert len(db.outbox(uploaded_order, "task")) == 2


def test_persist_runs_only_when_still_owner(
    app_engine: Engine, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    """期限切れで別の試行が引き継いだ後の書き込みでは、`persist` は呼ばれず何も書かない。"""
    t, oid = uploaded_order.tenant_id, uploaded_order.order_id
    calls: list[tuple[int, str, str]] = []

    def result(who: int) -> StageResult:
        def persist(session: Session, order: Order) -> None:
            assert order.id == oid
            # 状態を変える前に呼ばれる
            calls.append((who, order.stage, order.status))
            order.order_number = f"by-{who}"

        return StageResult(output={}, review_reasons=[], progress_text=None, persist=persist)

    assert claim(app_engine, t, oid, Stage.intake, clock.now()) == Claimed(1)
    clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    assert claim(app_engine, t, oid, Stage.intake, clock.now()) == Claimed(2)
    old = StageContext(t, oid, Stage.intake, 1)
    new = StageContext(t, oid, Stage.intake, 2)

    assert commit_result(app_engine, old, result(1), clock.now()) == "discarded"
    assert calls == []
    assert commit_result(app_engine, new, result(2), clock.now()) == "committed"
    assert calls == [(2, "intake", "processing")]
    # 段階が進んだ後の古い試行も persist を呼ばない
    assert commit_result(app_engine, old, result(1), clock.now()) == "discarded"
    assert calls == [(2, "intake", "processing")]
    with db.engine.connect() as c:
        number = c.execute(text("SELECT order_number FROM orders WHERE id = :i"), {"i": oid})
        assert number.scalar_one() == "by-2"


def test_persist_reasons_stop_the_order(
    app_engine: Engine, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    """`persist` が返した理由は、handler の理由の後ろに足され、注文を確認待ちで止める。"""
    t, oid = uploaded_order.tenant_id, uploaded_order.order_id

    def persist(session: Session, order: Order) -> list[str]:
        return ["在庫が足りません。"]

    result = StageResult(
        output={}, review_reasons=["先の理由。"], progress_text=None, persist=persist
    )
    assert claim(app_engine, t, oid, Stage.intake, clock.now()) == Claimed(1)

    assert commit_result(
        app_engine, StageContext(t, oid, Stage.intake, 1), result, clock.now()
    ) == ("committed")

    o = db.order(uploaded_order)
    assert (o.stage, o.status, o.review_reasons, o.ever_flagged) == (
        "intake",
        "needs_review",
        ["先の理由。", "在庫が足りません。"],
        True,
    )
    assert [r.stage for r in db.outbox(uploaded_order, "task")] == ["intake"]  # 次へ進まない


def _bad_persist(kind: str) -> StageResult:
    def raises(session: Session, order: Order) -> None:
        raise ValueError("persist broke")

    def violates(session: Session, order: Order) -> None:
        order.customer_id = uuid4()  # 無い取引先: 外部キー違反は書き込みの確定（flush）で起きる

    persist = raises if kind == "raises" else violates
    return StageResult(output={}, review_reasons=[], progress_text=None, persist=persist)


@pytest.mark.parametrize(
    ("kind", "error_prefix"),
    [("raises", "ValueError: persist broke"), ("violates", "IntegrityError: ")],
)
def test_persist_error_is_a_stage_failure(
    deps: WorkerDeps, uploaded_order: Ord, db: Db, clock: FixedClock, kind: str, error_prefix: str
) -> None:
    """書き込みの中の失敗（persist の例外・DB の制約違反）も、handler の失敗と同じく再試行し、
    最後の配信で failed にする。500 にせず、試行の行に理由を残す。"""
    d = with_handler(deps, Stage.intake, lambda ctx: _bad_persist(kind))
    assert run(d, uploaded_order, Stage.intake, retry_count=0, max_attempts=2) == "retry"
    o = db.order(uploaded_order)
    assert (o.stage, o.status, o.lease_until) == ("intake", "processing", clock.now())
    clock.advance(1)
    assert run(d, uploaded_order, Stage.intake, retry_count=1, max_attempts=2) == "failed"

    o = db.order(uploaded_order)
    assert (o.stage, o.status, o.lease_until) == ("intake", "failed", None)
    runs = db.runs(uploaded_order, "intake")
    assert [(r.attempt, r.outcome) for r in runs] == [(1, "discarded"), (2, "failed")]
    assert all(r.error.startswith(error_prefix) for r in runs)
    assert all(r.output is None for r in runs)  # 書き込みは巻き戻っている
    assert [r.stage for r in db.outbox(uploaded_order, "task")] == ["intake"]
    with db.engine.connect() as c:
        customer = c.execute(
            text("SELECT customer_id FROM orders WHERE id = :i"), {"i": uploaded_order.order_id}
        ).scalar_one()
    assert customer is None


def test_commit_records_input_usage_and_duration(
    deps: WorkerDeps, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    def handler(ctx: StageContext) -> StageResult:
        clock.advance(2.25)  # AI の呼び出しの間に時間が経つ
        return StageResult(
            output={"ok": True},
            review_reasons=[],
            progress_text=None,
            input={"prompt_version": "v9"},
            usage=StageUsage(model="m-1", input_tokens=900, output_tokens=30),
        )

    assert run(with_handler(deps, Stage.intake, handler), uploaded_order, Stage.intake) == (
        "committed"
    )
    # usage の無い段階（素通り）は、所要時間だけを書く
    clock.advance(1)
    assert run(deps, uploaded_order, Stage.extraction) == "committed"
    with db.engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT stage, input, model, input_tokens, output_tokens, duration_ms"
                " FROM stage_runs WHERE order_id = :i ORDER BY started_at"
            ),
            {"i": uploaded_order.order_id},
        ).all()
    assert [tuple(r) for r in rows] == [
        ("intake", {"prompt_version": "v9"}, "m-1", 900, 30, 2250),
        ("extraction", None, None, None, None, 0),
    ]


def test_failure_records_duration(
    deps: WorkerDeps, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    def boom(ctx: StageContext) -> StageResult:
        clock.advance(0.5)
        raise RuntimeError("boom")

    assert run(with_handler(deps, Stage.intake, boom), uploaded_order, Stage.intake) == "retry"
    with db.engine.connect() as c:
        duration = c.execute(
            text("SELECT duration_ms FROM stage_runs WHERE order_id = :i"),
            {"i": uploaded_order.order_id},
        ).scalar_one()
    assert duration == 500


@pytest.mark.parametrize("order", ["stale_writes_first", "simultaneous"])
def test_concurrent_delivery_commits_once(
    deps: WorkerDeps, uploaded_order: Ord, db: Db, clock: FixedClock, order: str
) -> None:
    """同じ段階が2回配信され、2つの試行が同時に処理中になり、両方が書き込もうとする。

    1つ目が受け取って handler に入ったら時計を期限の先へ進め、2つ目が引き継いで受け取る。
    両方の handler が barrier で揃う（2つの試行が同時に処理中）。
    - stale_writes_first: 2つ目は、1つ目の書き込みが終わるのを待ってから戻る（古い試行が先に書く）。
    - simultaneous: 両方がすぐ戻り、同時に書き込む（行ロックで順番になる）。
    どちらでも、書けるのは最新の試行の1回だけ。
    """
    barrier = threading.Barrier(2, timeout=10)
    first_in_handler = threading.Event()

    def first_attempt_finished() -> bool:
        return any(r.attempt == 1 and r.outcome is not None for r in db.runs(uploaded_order))

    def handler(ctx: StageContext) -> StageResult:
        if ctx.attempt == 1:
            clock.advance(LEASE_SECONDS[Stage.intake] + 1)
            first_in_handler.set()
        barrier.wait()  # 両方の試行が処理中（トランザクションの外）にいる
        if order == "stale_writes_first" and ctx.attempt == 2:
            deadline = time.monotonic() + 10
            while not first_attempt_finished():
                assert time.monotonic() < deadline
                time.sleep(0.01)
        return StageResult(output={"attempt": ctx.attempt}, review_reasons=[], progress_text=None)

    d = with_handler(deps, Stage.intake, handler)
    outcomes: dict[str, str] = {}
    errors: list[BaseException] = []

    def deliver(name: str) -> None:
        try:
            outcomes[name] = run(d, uploaded_order, Stage.intake)
        except BaseException as e:  # noqa: BLE001
            errors.append(e)

    a = threading.Thread(target=deliver, args=("a",))
    b = threading.Thread(target=deliver, args=("b",))
    a.start()
    assert first_in_handler.wait(10)
    b.start()
    a.join(15)
    b.join(15)

    assert not errors
    assert outcomes == {"a": "discarded", "b": "committed"}
    runs = db.runs(uploaded_order, "intake")
    assert [(r.attempt, r.outcome) for r in runs] == [(1, "discarded"), (2, "committed")]
    assert runs[1].output == {"attempt": 2}
    o = db.order(uploaded_order)
    assert (o.stage, o.status) == ("extraction", "queued")
    assert [r.stage for r in db.outbox(uploaded_order, "task")] == ["intake", "extraction"]


def test_concurrent_claims_only_one_wins(
    app_engine: Engine, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    barrier = threading.Barrier(2, timeout=10)
    results: list[object] = []
    lock = threading.Lock()

    def go() -> None:
        barrier.wait()
        r = claim(
            app_engine, uploaded_order.tenant_id, uploaded_order.order_id, Stage.intake, clock.now()
        )
        with lock:
            results.append(r)

    threads = [threading.Thread(target=go) for _ in range(2)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(15)
    assert sorted(map(repr, results)) == sorted([repr(Busy()), repr(Claimed(1))])
    assert [r.attempt for r in db.runs(uploaded_order)] == [1]


def test_needs_review_stops_pipeline(deps: WorkerDeps, uploaded_order: Ord, db: Db) -> None:
    def flag(ctx: StageContext) -> StageResult:
        return StageResult(output={"x": 1}, review_reasons=["unmatched_sku"], progress_text=None)

    d = with_handler(deps, Stage.matching, flag)
    run(d, uploaded_order, Stage.intake)
    run(d, uploaded_order, Stage.extraction)
    assert run(d, uploaded_order, Stage.matching) == "committed"

    o = db.order(uploaded_order)
    assert (o.stage, o.status) == ("matching", "needs_review")
    assert o.review_reasons == ["unmatched_sku"]
    assert o.ever_flagged is True
    assert o.lease_until is None
    assert [r.stage for r in db.outbox(uploaded_order, "task")] == [
        "intake",
        "extraction",
        "matching",
    ]
    last = db.outbox(uploaded_order)[-2:]
    assert {(r.kind, r.stage) for r in last} == {("summary", "matching"), ("activity", "matching")}
    assert [
        str(r.payload.get("message", "")).endswith(" の照合で確認が必要です") for r in last
    ] == [r.kind == "activity" for r in last]
    assert [r.payload["status"] for r in last if r.kind == "summary"] == ["needs_review"]
    assert db.runs(uploaded_order, "matching")[0].outcome == "committed"
    # 再配信は何もしない
    assert run(d, uploaded_order, Stage.matching) == "already_done"
    assert db.order(uploaded_order).status == "needs_review"


def test_handler_error_retries_then_fails_on_last_attempt(
    deps: WorkerDeps, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    def boom(ctx: StageContext) -> StageResult:
        raise RuntimeError(f"boom {ctx.attempt}")

    d = with_handler(deps, Stage.intake, boom)
    assert run(d, uploaded_order, Stage.intake, retry_count=0, max_attempts=3) == "retry"
    o = db.order(uploaded_order)
    assert (o.status, o.lease_until) == ("processing", clock.now())  # すぐ引き継げる
    clock.advance(1)
    assert run(d, uploaded_order, Stage.intake, retry_count=1, max_attempts=3) == "retry"
    clock.advance(1)
    assert run(d, uploaded_order, Stage.intake, retry_count=2, max_attempts=3) == "failed"

    o = db.order(uploaded_order)
    assert (o.stage, o.status, o.lease_until) == ("intake", "failed", None)
    runs = db.runs(uploaded_order, "intake")
    # 失敗した試行は、次の試行が引き継いだときに discarded になる（error は残す）
    assert [(r.attempt, r.outcome) for r in runs] == [
        (1, "discarded"),
        (2, "discarded"),
        (3, "failed"),
    ]
    assert [r.error for r in runs] == [
        "RuntimeError: boom 1",
        "RuntimeError: boom 2",
        "RuntimeError: boom 3",
    ]
    assert all(r.finished_at is not None for r in runs)
    last = db.outbox(uploaded_order)[-2:]
    assert {(r.kind, r.stage, r.attempt) for r in last} == {
        ("summary", "intake", 3),
        ("activity", "intake", 3),
    }
    assert [str(r.payload.get("message", "")).endswith("の受付に失敗しました") for r in last] == [
        r.kind == "activity" for r in last
    ]
    assert [r.payload["status"] for r in last if r.kind == "summary"] == ["failed"]
    assert [r.stage for r in db.outbox(uploaded_order, "task")] == ["intake"]
    clock.advance(1)
    assert run(d, uploaded_order, Stage.intake) == "already_done"


def test_extraction_lease_is_10_minutes_others_3(
    app_engine: Engine, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    minutes = {s: LEASE_SECONDS[s] // 60 for s in WORK_STAGES}
    assert minutes == {s: (10 if s is Stage.extraction else 3) for s in WORK_STAGES}
    assert set(LEASE_SECONDS) == set(WORK_STAGES)
    t, oid = uploaded_order.tenant_id, uploaded_order.order_id
    for stage in WORK_STAGES:
        now = clock.now()
        assert claim(app_engine, t, oid, stage, now) == Claimed(1)
        expected = 600 if stage is Stage.extraction else 180
        assert db.order(uploaded_order).lease_until == now + timedelta(seconds=expected)
        ctx = StageContext(t, oid, stage, 1)
        assert commit_result(app_engine, ctx, passthrough(), now) == "committed"
        clock.advance(1)


def test_version_increments_on_each_transition(
    deps: WorkerDeps, uploaded_order: Ord, db: Db, clock: FixedClock, run_all: RunAll
) -> None:
    t, oid = uploaded_order.tenant_id, uploaded_order.order_id
    e = deps.engine
    assert e is not None
    assert db.order(uploaded_order).version == 1
    assert claim(e, t, oid, Stage.intake, clock.now()) == Claimed(1)
    assert db.order(uploaded_order).version == 2  # queued → processing
    clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    assert claim(e, t, oid, Stage.intake, clock.now()) == Claimed(2)
    assert db.order(uploaded_order).version == 2  # 引継ぎは状態が変わらないので増やさない
    ctx = StageContext(t, oid, Stage.intake, 2)
    assert commit_result(e, ctx, passthrough(), clock.now()) == "committed"
    assert db.order(uploaded_order).version == 3  # intake → extraction
    assert commit_result(e, ctx, passthrough(), clock.now()) == "discarded"
    assert db.order(uploaded_order).version == 3  # 捨てた書き込みは注文を変えない
    # 同じ試行の二度目の書き込みは、確定済みの行を discarded で上書きしない
    assert [r.outcome for r in db.runs(uploaded_order, "intake")] == ["discarded", "committed"]
    run_all(uploaded_order)
    # 残り4段階でそれぞれ「受け取り」と「書き込み」の2回
    assert db.order(uploaded_order).version == 3 + 4 * 2


def test_passthrough_handlers_cover_every_work_stage() -> None:
    assert set(PASSTHROUGH_HANDLERS) == set(WORK_STAGES)
    for stage, h in PASSTHROUGH_HANDLERS.items():
        ctx = StageContext(UUID(int=1), UUID(int=2), stage, 1)
        assert h(ctx) == passthrough()


def client_for(deps: WorkerDeps) -> TestClient:
    return TestClient(create_worker(deps))


def test_worker_endpoint_maps_outcomes_to_http(
    deps: WorkerDeps, uploaded_order: Ord, clock: FixedClock
) -> None:
    body = {
        "tenant_id": str(uploaded_order.tenant_id),
        "order_id": str(uploaded_order.order_id),
    }

    def post(c: TestClient, stage: str, retry: int | None = None):
        headers = {} if retry is None else {"X-CloudTasks-TaskRetryCount": str(retry)}
        return c.post(f"/internal/tasks/{stage}", json={**body, "stage": stage}, headers=headers)

    with client_for(deps) as c:
        r = post(c, "intake")
        assert (r.status_code, r.json()) == (200, {"outcome": "committed"})
        r = post(c, "intake")
        assert (r.status_code, r.json()) == (200, {"outcome": "already_done"})
        e = deps.engine
        assert e is not None
        claim(e, uploaded_order.tenant_id, uploaded_order.order_id, Stage.extraction, clock.now())
        r = post(c, "extraction")
        assert (r.status_code, r.json()) == (503, {"outcome": "busy"})
        r = c.post("/internal/tasks/matching", json={**body, "stage": "intake"})
        assert r.status_code == 422

    clock.advance(LEASE_SECONDS[Stage.extraction] + 1)

    def boom(ctx: StageContext) -> StageResult:
        raise RuntimeError("boom")

    failing = with_handler(deps, Stage.extraction, boom)
    max_attempts = deps.settings.max_task_attempts
    with client_for(failing) as c:
        r = post(c, "extraction", retry=0)
        assert (r.status_code, r.json()) == (503, {"outcome": "retry"})
        clock.advance(1)
        r = post(c, "extraction", retry=max_attempts - 1)
        assert (r.status_code, r.json()) == (200, {"outcome": "failed"})


def test_task_for_invisible_order_is_dropped_with_error_log(
    deps: WorkerDeps,
    uploaded_order: Ord,
    db: Db,
    make_tenant: MakeTenant,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """会社IDが注文と合わないタスク（RLS で注文が見えない）は 200 で捨てるが、ERROR で記録する。"""
    other = make_tenant("other")
    before = db.order(uploaded_order)
    e = deps.engine
    assert e is not None
    oid = uploaded_order.order_id
    assert claim(e, other, oid, Stage.intake, deps.clock.now()) == NotFound()
    # 見える注文の「段階が違う」は今までどおり AlreadyDone
    assert claim(e, uploaded_order.tenant_id, oid, Stage.reply, deps.clock.now()) == AlreadyDone()

    body = {"tenant_id": str(other), "order_id": str(oid), "stage": "intake"}
    with caplog.at_level(logging.ERROR), client_for(deps) as c:
        r = c.post("/internal/tasks/intake", json=body)
    assert (r.status_code, r.json()) == (200, {"outcome": "not_found"})
    assert db.order(uploaded_order) == before
    assert db.runs(uploaded_order) == []
    errors = [rec for rec in caplog.records if rec.levelno == logging.ERROR]
    assert len(errors) == 1
    msg = errors[0].getMessage()
    assert str(other) in msg and str(oid) in msg and "intake" in msg


def test_takeover_marks_earlier_open_attempts_discarded(
    app_engine: Engine, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    t, oid = uploaded_order.tenant_id, uploaded_order.order_id
    assert claim(app_engine, t, oid, Stage.intake, clock.now()) == Claimed(1)
    clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    assert claim(app_engine, t, oid, Stage.intake, clock.now()) == Claimed(2)
    runs = db.runs(uploaded_order, "intake")
    assert [(r.attempt, r.outcome) for r in runs] == [(1, "discarded"), (2, None)]
    assert runs[0].finished_at == clock.now()
    assert runs[1].finished_at is None


def test_claim_marks_failed_when_attempt_cap_reached(
    deps: WorkerDeps, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    """落ち続ける段階は、上限の回数の試行で止めて failed にする（無限に引き継がない）。"""
    assert MAX_STAGE_ATTEMPTS == 5
    for _ in range(MAX_STAGE_ATTEMPTS):
        with pytest.raises(SimulatedCrash):
            run(deps, uploaded_order, Stage.intake, crash=crash_at("after_claim"))
        clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    version = db.order(uploaded_order).version
    e = deps.engine
    assert e is not None
    t, oid = uploaded_order.tenant_id, uploaded_order.order_id
    assert claim(e, t, oid, Stage.intake, clock.now()) == AttemptCapExceeded()

    o = db.order(uploaded_order)
    assert (o.stage, o.status, o.lease_until, o.version) == ("intake", "failed", None, version + 1)
    runs = db.runs(uploaded_order, "intake")
    assert [(r.attempt, r.outcome) for r in runs] == [
        *[(n, "discarded") for n in range(1, MAX_STAGE_ATTEMPTS)],
        (MAX_STAGE_ATTEMPTS, "failed"),
    ]
    assert runs[-1].error == "attempt cap exceeded"
    assert runs[-1].finished_at == clock.now()
    last = db.outbox(uploaded_order)[-2:]
    assert {(r.kind, r.stage, r.attempt) for r in last} == {
        ("summary", "intake", MAX_STAGE_ATTEMPTS),
        ("activity", "intake", MAX_STAGE_ATTEMPTS),
    }
    assert [str(r.payload.get("message", "")).endswith("の受付に失敗しました") for r in last] == [
        r.kind == "activity" for r in last
    ]
    assert [r.payload["status"] for r in last if r.kind == "summary"] == ["failed"]
    clock.advance(1)
    assert run(deps, uploaded_order, Stage.intake) == "already_done"


def test_run_stage_reports_failed_at_attempt_cap(
    deps: WorkerDeps, uploaded_order: Ord, db: Db, clock: FixedClock
) -> None:
    for _ in range(MAX_STAGE_ATTEMPTS):
        with pytest.raises(SimulatedCrash):
            run(deps, uploaded_order, Stage.intake, crash=crash_at("after_claim"))
        clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    assert run(deps, uploaded_order, Stage.intake) == "failed"
    assert db.order(uploaded_order).status == "failed"
    assert len(db.runs(uploaded_order, "intake")) == MAX_STAGE_ATTEMPTS


def _crash_to_cap(deps: WorkerDeps, o: Ord, clock: FixedClock) -> None:
    for _ in range(MAX_STAGE_ATTEMPTS):
        with pytest.raises(SimulatedCrash):
            run(deps, o, Stage.intake, crash=crash_at("after_claim"))
        clock.advance(LEASE_SECONDS[Stage.intake] + 1)


def _set_floor(engine: Engine, o: Ord, floor: int, *, status: str | None = None) -> None:
    """人が再開・再実行したときの数え直し（`attempt_floors`）を直接書く。"""
    with engine.begin() as c:
        c.execute(
            text(
                "UPDATE orders SET attempt_floors = jsonb_build_object('intake', :n),"
                " status = COALESCE(CAST(:s AS text), status) WHERE id = :o"
            ),
            {"n": floor, "s": status, "o": o.order_id},
        )


def test_claim_cap_counts_from_attempt_floor(
    deps: WorkerDeps, uploaded_order: Ord, clock: FixedClock, operator_engine: Engine
) -> None:
    """上限は「試行番号 − attempt_floors[段階]」で数える（人が再開した後は数え直す）。"""
    _crash_to_cap(deps, uploaded_order, clock)
    _set_floor(operator_engine, uploaded_order, MAX_STAGE_ATTEMPTS)
    e = deps.engine
    assert e is not None
    t, oid = uploaded_order.tenant_id, uploaded_order.order_id
    assert claim(e, t, oid, Stage.intake, clock.now()) == Claimed(MAX_STAGE_ATTEMPTS + 1)
    clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    for n in range(MAX_STAGE_ATTEMPTS + 2, 2 * MAX_STAGE_ATTEMPTS + 1):
        assert claim(e, t, oid, Stage.intake, clock.now()) == Claimed(n)
        clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    # 数え直してからも、上限の回数で止める
    assert claim(e, t, oid, Stage.intake, clock.now()) == AttemptCapExceeded()


def test_sweeper_requeues_expired_processing_above_floor(
    deps: WorkerDeps, uploaded_order: Ord, db: Db, clock: FixedClock, operator_engine: Engine
) -> None:
    _crash_to_cap(deps, uploaded_order, clock)
    _set_floor(operator_engine, uploaded_order, MAX_STAGE_ATTEMPTS)
    with pytest.raises(SimulatedCrash):
        run(deps, uploaded_order, Stage.intake, crash=crash_at("after_claim"))
    clock.advance(LEASE_SECONDS[Stage.intake] + 1)

    sweep(deps, clock.now())

    assert db.order(uploaded_order).status == "processing"
    last = db.outbox(uploaded_order, "task")[-1]
    assert (last.stage, last.attempt) == ("intake", MAX_STAGE_ATTEMPTS + 2)


def test_sweeper_requeues_stale_queued_above_floor(
    deps: WorkerDeps, uploaded_order: Ord, db: Db, clock: FixedClock, operator_engine: Engine
) -> None:
    _crash_to_cap(deps, uploaded_order, clock)
    _set_floor(operator_engine, uploaded_order, MAX_STAGE_ATTEMPTS, status="queued")
    clock.advance(STALE_QUEUED_SECONDS + 1)

    sweep(deps, clock.now())

    assert db.order(uploaded_order).status == "queued"
    last = db.outbox(uploaded_order, "task")[-1]
    assert (last.stage, last.attempt) == ("intake", MAX_STAGE_ATTEMPTS + 1)
