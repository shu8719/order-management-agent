"""outbox の送信（dispatch_outbox）と見回り（sweep）、Cloud Tasks の差し替え。"""

from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
from conftest import World
from fastapi.testclient import TestClient
from sqlalchemy import Engine, Row, text

from juhacchu.contract.firestore_docs import OrderSummaryDoc
from juhacchu.documents.ingest import ingest_document
from juhacchu.pipeline import sweeper as sweeper_module
from juhacchu.pipeline.outbox import dispatch_outbox
from juhacchu.pipeline.runner import MAX_STAGE_ATTEMPTS, Claimed, claim
from juhacchu.pipeline.stages import LEASE_SECONDS, Stage
from juhacchu.pipeline.sweeper import STALE_QUEUED_SECONDS, sweep
from juhacchu.settings import Settings
from juhacchu.testing.fakes import (
    FixedClock,
    InMemoryBlobStore,
    RecordingSummaryStore,
    RecordingTaskQueue,
)
from juhacchu.worker.app import WorkerDeps, create_worker

FIX = Path(__file__).parent / "fixtures"
PDF = (FIX / "order.pdf").read_bytes()
PNG = (FIX / "order.png").read_bytes()
MakeTenant = Callable[[str], UUID]


def ingest(engine: Engine, tenant: UUID, data: bytes = PDF) -> UUID:
    """アップロードと同じ書き込み（outbox に task・summary・activity）。送信はしない。"""
    r = ingest_document(
        engine,
        InMemoryBlobStore(),
        tenant_id=tenant,
        data=data,
        filename="x",
        source="upload",
        now=FixedClock().now(),
    )
    return r.order_id


def outbox(engine: Engine, order_id: UUID, kind: str | None = None) -> list[Row[Any]]:
    with engine.connect() as c:
        return list(
            c.execute(
                text(
                    "SELECT id, kind, stage, attempt, task_name, sent_at, last_error FROM outbox"
                    " WHERE order_id = :o AND (CAST(:k AS text) IS NULL OR kind = :k)"
                    " ORDER BY created_at, id"
                ),
                {"o": order_id, "k": kind},
            ).all()
        )


def order_row(engine: Engine, order_id: UUID) -> Row[Any]:
    with engine.connect() as c:
        return c.execute(
            text("SELECT stage, status, version, lease_until FROM orders WHERE id = :o"),
            {"o": order_id},
        ).one()


def runs(engine: Engine, order_id: UUID) -> list[tuple[int, str | None, str | None]]:
    with engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT attempt, outcome, error FROM stage_runs"
                " WHERE order_id = :o ORDER BY attempt"
            ),
            {"o": order_id},
        ).all()
    return [(r.attempt, r.outcome, r.error) for r in rows]


@pytest.fixture
def tenant(make_tenant: MakeTenant) -> UUID:
    return make_tenant("outbox")


@pytest.fixture
def queue() -> RecordingTaskQueue:
    return RecordingTaskQueue()


@pytest.fixture
def summaries() -> RecordingSummaryStore:
    return RecordingSummaryStore()


@pytest.fixture
def clock() -> FixedClock:
    return FixedClock()


@pytest.fixture
def deps(
    app_engine: Engine,
    settings: Settings,
    queue: RecordingTaskQueue,
    summaries: RecordingSummaryStore,
    clock: FixedClock,
) -> WorkerDeps:
    return WorkerDeps(
        engine=app_engine,
        blobs=InMemoryBlobStore(),
        tasks=queue,
        summaries=summaries,
        clock=clock,
        settings=settings,
    )


# ---- dispatch_outbox ----


def test_dispatch_marks_sent_and_enqueues_with_deterministic_name(
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    summaries: RecordingSummaryStore,
) -> None:
    order_id = ingest(app_engine, tenant)
    assert queue.tasks == []

    sent = dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant)

    assert sent == 3
    assert queue.tasks[0].task_name == f"{order_id}-intake-1"
    assert queue.tasks[0].url_path == "/internal/tasks/intake"
    assert queue.tasks[0].payload == {
        "tenant_id": str(tenant),
        "order_id": str(order_id),
        "stage": "intake",
    }
    rows = outbox(operator_engine, order_id)
    assert all(r.sent_at is not None and r.last_error is None for r in rows)
    summary = summaries.summaries[(tenant, order_id)]
    assert (summary.stage, summary.status, summary.receiptNo) == ("intake", "queued", 1)
    activity_row = next(r for r in rows if r.kind == "activity")
    activity = summaries.activities[(tenant, activity_row.id)]  # イベントID = outbox の行ID
    assert (activity.orderId, activity.agentId) == (str(order_id), "intake")
    # 送信済みの行は二度と送らない
    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant) == 0
    assert len(queue.tasks) == 1


def test_duplicate_enqueue_is_treated_as_success(
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    summaries: RecordingSummaryStore,
) -> None:
    order_id = ingest(app_engine, tenant)
    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant) == 3
    # 送った直後、送信済みを書く前に落ちた状態を作る（行は未送信に戻る）
    with operator_engine.begin() as c:
        c.execute(text("UPDATE outbox SET sent_at = NULL WHERE order_id = :o"), {"o": order_id})

    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant) == 3

    assert [t.task_name for t in queue.tasks] == [f"{order_id}-intake-1"]  # 1つにまとまる
    assert all(r.sent_at is not None for r in outbox(operator_engine, order_id))
    assert len([k for k in summaries.activities if k[0] == tenant]) == 1  # 同じイベントIDで上書き


def test_failed_row_is_kept_with_error_and_others_continue(
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    summaries: RecordingSummaryStore,
) -> None:
    first = ingest(app_engine, tenant, PDF)
    second = ingest(app_engine, tenant, PNG)
    queue.fail_next = True  # 古い方（first）の task の登録が失敗する

    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant) == 5

    failed = outbox(operator_engine, first, "task")[0]
    assert failed.sent_at is None
    assert failed.last_error == "RuntimeError: enqueue failed (fail_next)"
    assert [t.task_name for t in queue.tasks] == [f"{second}-intake-1"]
    for oid in (first, second):
        assert all(r.sent_at is not None for r in outbox(operator_engine, oid) if r.kind != "task")

    # 次の送信（見回り）で送り直す
    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant) == 1
    assert outbox(operator_engine, first, "task")[0].sent_at is not None
    assert {t.task_name for t in queue.tasks} == {f"{first}-intake-1", f"{second}-intake-1"}


def test_summary_failure_does_not_block_tasks(
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    summaries: RecordingSummaryStore,
) -> None:
    order_id = ingest(app_engine, tenant)
    summaries.fail = True

    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant) == 1

    assert [t.task_name for t in queue.tasks] == [f"{order_id}-intake-1"]
    rows = {r.kind: r for r in outbox(operator_engine, order_id)}
    assert rows["task"].sent_at is not None
    for kind in ("summary", "activity"):
        assert rows[kind].sent_at is None
        assert rows[kind].last_error == "RuntimeError: summary store down (fail)"


def test_task_failure_does_not_block_summary_and_activity(
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    summaries: RecordingSummaryStore,
) -> None:
    order_id = ingest(app_engine, tenant)
    queue.fail_next = True

    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant) == 2

    assert queue.tasks == []
    assert (tenant, order_id) in summaries.summaries
    rows = {r.kind: r for r in outbox(operator_engine, order_id)}
    assert (rows["summary"].sent_at is not None, rows["activity"].sent_at is not None) == (
        True,
        True,
    )


class FailFirstSummary(RecordingSummaryStore):
    """最初の put_order_summary だけ失敗する。"""

    def __init__(self) -> None:
        super().__init__()
        self.failed_once = False

    def put_order_summary(self, tenant_id: UUID, order_id: UUID, doc: OrderSummaryDoc) -> None:
        if not self.failed_once:
            self.failed_once = True
            raise RuntimeError("first summary write failed")
        super().put_order_summary(tenant_id, order_id, doc)


def test_later_rows_of_same_order_and_kind_wait_for_the_failed_one(
    app_engine: Engine, operator_engine: Engine, tenant: UUID, queue: RecordingTaskQueue
) -> None:
    """古い要約が新しい要約の後に届いて上書きしないよう、同じ注文・同じ種類は順に送る。"""
    order_id = ingest(app_engine, tenant)
    assert claim(app_engine, tenant, order_id, Stage.intake, FixedClock().now()) is not None
    store = FailFirstSummary()

    dispatch_outbox(app_engine, queue, store, tenant_id=tenant)

    older, newer = outbox(operator_engine, order_id, "summary")
    assert (older.sent_at, older.last_error) == (None, "RuntimeError: first summary write failed")
    assert (newer.sent_at, newer.last_error) == (None, None)  # 今回は送らない
    assert store.summaries == {}
    assert all(r.sent_at is not None for r in outbox(operator_engine, order_id, "activity"))

    dispatch_outbox(app_engine, queue, store, tenant_id=tenant)
    assert all(r.sent_at is not None for r in outbox(operator_engine, order_id, "summary"))
    assert store.summaries[(tenant, order_id)].status == "processing"


def test_limit_applies_per_kind(
    app_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    summaries: RecordingSummaryStore,
) -> None:
    """ある種類の行が溜まっていても、ほかの種類は送られる。"""
    ingest(app_engine, tenant, PDF)
    ingest(app_engine, tenant, PNG)
    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant, limit=1) == 3
    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant, limit=1) == 3
    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant, limit=1) == 0


def test_dispatch_for_one_order_leaves_others(
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    make_tenant: MakeTenant,
    queue: RecordingTaskQueue,
    summaries: RecordingSummaryStore,
) -> None:
    mine = ingest(app_engine, tenant, PDF)
    other_order = ingest(app_engine, tenant, PNG)
    other_tenant = make_tenant("other")
    foreign = ingest(app_engine, other_tenant, PDF)

    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant, order_id=mine) == 3

    assert [t.task_name for t in queue.tasks] == [f"{mine}-intake-1"]
    assert all(r.sent_at is None for r in outbox(operator_engine, other_order))
    # 会社は RLS で分かれる: 他社の注文IDを渡しても送らない
    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant, order_id=foreign) == 0
    assert all(r.sent_at is None for r in outbox(operator_engine, foreign))


# ---- 送るタイミング: アップロードの直後と、各段階の書き込みの直後 ----


def test_upload_and_stage_commit_dispatch_immediately(world: World) -> None:
    world.upload()
    assert [t.task_name for t in world.queue.tasks] == [f"{world.order_id}-intake-1"]
    assert world.summaries.summaries[(world.tenant_id, world.order_id)].status == "queued"

    assert world.deliver_next() == "committed"

    assert [t.task_name for t in world.queue.tasks_for_stage("extraction")] == [
        f"{world.order_id}-extraction-1"
    ]
    summary = world.summaries.summaries[(world.tenant_id, world.order_id)]
    assert (summary.stage, summary.status) == ("extraction", "queued")


# ---- sweep ----


def test_sweep_iterates_all_tenants(
    deps: WorkerDeps,
    app_engine: Engine,
    operator_engine: Engine,
    make_tenant: MakeTenant,
    queue: RecordingTaskQueue,
    clock: FixedClock,
) -> None:
    a, b = make_tenant("sweep-a"), make_tenant("sweep-b")
    oa, ob = ingest(app_engine, a), ingest(app_engine, b)

    report = sweep(deps, clock.now())

    names = {t.task_name for t in queue.tasks}
    assert {f"{oa}-intake-1", f"{ob}-intake-1"} <= names
    assert report.dispatched >= 6
    for oid in (oa, ob):
        assert all(r.sent_at is not None for r in outbox(operator_engine, oid))


def test_sweep_requeues_expired_lease_with_next_attempt(
    deps: WorkerDeps,
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    clock: FixedClock,
) -> None:
    order_id = ingest(app_engine, tenant)
    assert claim(app_engine, tenant, order_id, Stage.intake, clock.now()) is not None
    clock.advance(LEASE_SECONDS[Stage.intake])  # ちょうど期限: まだ期限内
    sweep(deps, clock.now())
    assert f"{order_id}-intake-2" not in {t.task_name for t in queue.tasks}

    clock.advance(1)
    report = sweep(deps, clock.now())

    assert report.requeued >= 1
    task = next(t for t in queue.tasks if t.task_name == f"{order_id}-intake-2")
    assert task.url_path == "/internal/tasks/intake"
    row = outbox(operator_engine, order_id, "task")[-1]
    assert (row.stage, row.attempt, row.sent_at is not None) == ("intake", 2, True)
    # 注文そのものは変えない（引き継ぐのは配信を受けた worker）
    assert order_row(operator_engine, order_id).status == "processing"


def test_sweep_marks_failed_instead_of_requeueing_beyond_cap(
    deps: WorkerDeps,
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    summaries: RecordingSummaryStore,
    clock: FixedClock,
) -> None:
    order_id = ingest(app_engine, tenant)
    for _ in range(MAX_STAGE_ATTEMPTS):  # 受け取った直後に落ちる、を上限まで繰り返す
        assert claim(app_engine, tenant, order_id, Stage.intake, clock.now()) is not None
        clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    version = order_row(operator_engine, order_id).version

    sweep(deps, clock.now())

    assert f"{order_id}-intake-{MAX_STAGE_ATTEMPTS + 1}" not in {t.task_name for t in queue.tasks}
    o = order_row(operator_engine, order_id)
    assert (o.stage, o.status, o.lease_until, o.version) == ("intake", "failed", None, version + 1)
    assert runs(operator_engine, order_id) == [
        *[(n, "discarded", None) for n in range(1, MAX_STAGE_ATTEMPTS)],
        (MAX_STAGE_ATTEMPTS, "failed", "attempt cap exceeded"),
    ]
    assert summaries.summaries[(tenant, order_id)].status == "failed"
    assert all(r.sent_at is not None for r in outbox(operator_engine, order_id))


def worker_client_for(deps: WorkerDeps) -> httpx.Client:
    return TestClient(create_worker(deps))


def test_sweep_endpoint(deps: WorkerDeps, app_engine: Engine, tenant: UUID) -> None:
    order_id = ingest(app_engine, tenant)
    with worker_client_for(deps) as c:
        r = c.post("/internal/sweep")
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"dispatched", "requeued"}
    assert body["dispatched"] >= 3
    queue = deps.tasks
    assert isinstance(queue, RecordingTaskQueue)
    assert f"{order_id}-intake-1" in {t.task_name for t in queue.tasks}


def task_names(queue: RecordingTaskQueue, order_id: UUID) -> list[str]:
    return [t.task_name for t in queue.tasks if t.task_name.startswith(str(order_id))]


def test_sweep_does_not_requeue_queued_order_until_it_is_stale(
    deps: WorkerDeps, app_engine: Engine, tenant: UUID, queue: RecordingTaskQueue, clock: FixedClock
) -> None:
    order_id = ingest(app_engine, tenant)  # queued のまま（配信は Cloud Tasks の再試行に任せる）
    sweep(deps, clock.now())  # 送り残しの intake-1 を送る
    clock.advance(STALE_QUEUED_SECONDS)  # ちょうど600秒: まだ古くない
    sweep(deps, clock.now())
    assert task_names(queue, order_id) == [f"{order_id}-intake-1"]


def test_sweep_requeues_stale_queued_order_with_a_new_task_name(
    deps: WorkerDeps,
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    clock: FixedClock,
) -> None:
    """Cloud Tasks が再試行を使い切って捨てたタスクの名前は、しばらく使えない（AlreadyExists は
    成功扱い）。そこで、試行番号を進めた新しい名前で登録し直す。"""
    order_id = ingest(app_engine, tenant)
    sweep(deps, clock.now())
    clock.advance(STALE_QUEUED_SECONDS + 1)

    report = sweep(deps, clock.now())

    assert report.requeued >= 1
    assert task_names(queue, order_id) == [f"{order_id}-intake-1", f"{order_id}-intake-2"]
    row = outbox(operator_engine, order_id, "task")[-1]
    assert (row.stage, row.attempt, row.sent_at is not None) == ("intake", 2, True)
    o = order_row(operator_engine, order_id)
    assert (o.stage, o.status) == ("intake", "queued")


def test_stale_queued_requeue_waits_another_period_before_the_next(
    deps: WorkerDeps, app_engine: Engine, tenant: UUID, queue: RecordingTaskQueue, clock: FixedClock
) -> None:
    order_id = ingest(app_engine, tenant)
    sweep(deps, clock.now())
    clock.advance(STALE_QUEUED_SECONDS + 1)
    sweep(deps, clock.now())  # intake-2
    clock.advance(60)  # 次の見回り（毎分）
    sweep(deps, clock.now())
    assert task_names(queue, order_id) == [f"{order_id}-intake-1", f"{order_id}-intake-2"]

    clock.advance(STALE_QUEUED_SECONDS)
    sweep(deps, clock.now())
    assert task_names(queue, order_id)[-1] == f"{order_id}-intake-3"


def test_stale_queued_order_at_attempt_cap_is_marked_failed(
    deps: WorkerDeps,
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    summaries: RecordingSummaryStore,
    clock: FixedClock,
) -> None:
    """送ったのに受け取られないタスク（送信後に Cloud Tasks が捨てた）は、上限まで登録し直したら
    `failed` にする。送れていないタスクの注文は対象外（下の2つのテスト）。"""
    order_id = ingest(app_engine, tenant)
    sweep(deps, clock.now())
    for _ in range(MAX_STAGE_ATTEMPTS - 1):  # intake-2 .. intake-5
        clock.advance(STALE_QUEUED_SECONDS + 1)
        sweep(deps, clock.now())
    assert task_names(queue, order_id)[-1] == f"{order_id}-intake-{MAX_STAGE_ATTEMPTS}"
    version = order_row(operator_engine, order_id).version

    clock.advance(STALE_QUEUED_SECONDS + 1)
    sweep(deps, clock.now())

    assert len(task_names(queue, order_id)) == MAX_STAGE_ATTEMPTS
    o = order_row(operator_engine, order_id)
    assert (o.stage, o.status, o.lease_until, o.version) == ("intake", "failed", None, version + 1)
    assert runs(operator_engine, order_id) == []
    assert summaries.summaries[(tenant, order_id)].status == "failed"
    assert all(r.sent_at is not None for r in outbox(operator_engine, order_id))


def test_stale_queued_order_with_an_unsent_task_is_not_requeued(
    deps: WorkerDeps,
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    clock: FixedClock,
) -> None:
    """Cloud Tasks に登録できない間（障害・一時停止）は、送信待ちのタスクがあるので登録し直さない。
    何度見回っても試行番号は進まず、`failed` にもならない。"""
    order_id = ingest(app_engine, tenant)
    queue.fail = True
    for _ in range(MAX_STAGE_ATTEMPTS + 1):
        clock.advance(STALE_QUEUED_SECONDS + 1)
        sweep(deps, clock.now())

    assert task_names(queue, order_id) == []
    rows = outbox(operator_engine, order_id, "task")
    assert [(r.attempt, r.sent_at) for r in rows] == [(1, None)]
    assert order_row(operator_engine, order_id).status == "queued"


def test_stale_queued_is_measured_from_when_the_task_was_sent(
    deps: WorkerDeps,
    app_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    clock: FixedClock,
) -> None:
    """注文の `updated_at` が古くても、タスクを送ってから `STALE_QUEUED_SECONDS` 経つまでは待つ。"""
    order_id = ingest(app_engine, tenant)
    queue.fail = True
    clock.advance(STALE_QUEUED_SECONDS * 3)
    sweep(deps, clock.now())
    queue.fail = False
    sweep(deps, clock.now())  # 送れた: ここから数える
    assert task_names(queue, order_id) == [f"{order_id}-intake-1"]

    clock.advance(STALE_QUEUED_SECONDS)
    sweep(deps, clock.now())
    assert task_names(queue, order_id) == [f"{order_id}-intake-1"]

    clock.advance(1)
    sweep(deps, clock.now())
    assert task_names(queue, order_id) == [f"{order_id}-intake-1", f"{order_id}-intake-2"]


def test_claim_after_stale_requeue_takes_the_issued_attempt_number(
    deps: WorkerDeps,
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    clock: FixedClock,
) -> None:
    """登録し直した intake-2 で受け取った試行は 2 番。落ちて期限が切れたときの登録し直しは
    intake-3 になり、使い済みの intake-2 と重ならない。"""
    order_id = ingest(app_engine, tenant)
    sweep(deps, clock.now())
    clock.advance(STALE_QUEUED_SECONDS + 1)
    sweep(deps, clock.now())  # intake-2

    claimed = claim(app_engine, tenant, order_id, Stage.intake, clock.now())
    assert claimed == Claimed(2)
    clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    sweep(deps, clock.now())

    assert task_names(queue, order_id)[-1] == f"{order_id}-intake-3"
    assert runs(operator_engine, order_id) == [(2, None, None)]


def break_summary_payload(operator_engine: Engine, order_id: UUID) -> None:
    """要約の payload を、文書として検証できない形に壊す。"""
    with operator_engine.begin() as c:
        c.execute(
            text(
                "UPDATE outbox SET payload = '{\"bad\": 1}'"
                " WHERE order_id = :o AND kind = 'summary'"
            ),
            {"o": order_id},
        )


def test_unbuildable_summary_row_does_not_block_task_dispatch(
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    summaries: RecordingSummaryStore,
) -> None:
    """1行の文書が作れなくても、その行だけ last_error で残し、task はほかと同じく送る。"""
    order_id = ingest(app_engine, tenant)
    break_summary_payload(operator_engine, order_id)

    assert dispatch_outbox(app_engine, queue, summaries, tenant_id=tenant) == 2

    assert [t.task_name for t in queue.tasks] == [f"{order_id}-intake-1"]
    rows = {r.kind: r for r in outbox(operator_engine, order_id)}
    assert rows["summary"].sent_at is None
    assert rows["summary"].last_error.startswith("ValidationError: ")
    assert rows["task"].sent_at is not None
    assert rows["activity"].sent_at is not None


def test_sweep_requeues_even_when_a_summary_row_cannot_be_built(
    deps: WorkerDeps,
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    queue: RecordingTaskQueue,
    clock: FixedClock,
) -> None:
    order_id = ingest(app_engine, tenant)
    assert claim(app_engine, tenant, order_id, Stage.intake, clock.now()) is not None
    clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    break_summary_payload(operator_engine, order_id)

    sweep(deps, clock.now())

    names = {t.task_name for t in queue.tasks}
    assert {f"{order_id}-intake-1", f"{order_id}-intake-2"} <= names


def test_sweep_requeues_even_when_dispatch_fails(
    deps: WorkerDeps,
    app_engine: Engine,
    operator_engine: Engine,
    tenant: UUID,
    clock: FixedClock,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """送信そのものが落ちても（DB の一時的な失敗等）、期限切れの登録し直しは outbox に残る。"""
    order_id = ingest(app_engine, tenant)
    assert claim(app_engine, tenant, order_id, Stage.intake, clock.now()) is not None
    clock.advance(LEASE_SECONDS[Stage.intake] + 1)

    def broken(*args: object, **kwargs: object) -> int:
        raise RuntimeError("dispatch down")

    monkeypatch.setattr(sweeper_module, "dispatch_outbox", broken)

    sweep(deps, clock.now())

    assert [(r.stage, r.attempt) for r in outbox(operator_engine, order_id, "task")] == [
        ("intake", 1),
        ("intake", 2),
    ]
