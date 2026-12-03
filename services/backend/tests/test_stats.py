"""本日の数字（設計書8.2 stats/today）: 日本時間の今日を数え直す。見回りが会社ごとに書く。"""

from datetime import UTC, date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from conftest import MakeTenant, World
from sqlalchemy import Engine, text

from juhacchu.db.engine import tenant_session
from juhacchu.pipeline.stages import LEASE_SECONDS, Stage
from juhacchu.summaries.stats import build_stats, today_in_jst
from juhacchu.testing.fakes import SimulatedCrash

TODAY = date(2026, 12, 3)
# 日本時間の 2026-12-03 00:00 は UTC の 2026-12-02 15:00
JST_MIDNIGHT = datetime(2026, 12, 2, 15, 0, tzinfo=UTC)


def add_order(
    engine: Engine,
    tenant_id: UUID,
    *,
    received_at: datetime,
    source: str = "upload",
    status: str = "queued",
    human_edited: bool = False,
    confirmed_at: datetime | None = None,
    reply_committed_at: datetime | None = None,
    other_runs: tuple[tuple[str, str, datetime], ...] = (),
) -> None:
    with engine.begin() as c:
        receipt_no = c.execute(
            text(
                "UPDATE tenants SET next_receipt_no = next_receipt_no + 1"
                " WHERE id = :t RETURNING next_receipt_no - 1"
            ),
            {"t": tenant_id},
        ).scalar_one()
        document_id = c.execute(
            text(
                "INSERT INTO documents (tenant_id, source, storage_path, content_type,"
                " page_count, sha256, received_at)"
                " VALUES (:t, :s, 'x', 'application/pdf', 1, :sha, :r) RETURNING id"
            ),
            {"t": tenant_id, "s": source, "sha": uuid4().hex, "r": received_at},
        ).scalar_one()
        order_id = c.execute(
            text(
                "INSERT INTO orders (tenant_id, receipt_no, document_id, stage, status,"
                " human_edited, confirmed_at)"
                " VALUES (:t, :n, :d, 'done', :st, :h, :c) RETURNING id"
            ),
            {
                "t": tenant_id,
                "n": receipt_no,
                "d": document_id,
                "st": status,
                "h": human_edited,
                "c": confirmed_at,
            },
        ).scalar_one()
        runs = list(other_runs)
        if reply_committed_at is not None:
            runs.append(("reply", "committed", reply_committed_at))
        for attempt, (stage, outcome, finished_at) in enumerate(runs, start=1):
            c.execute(
                text(
                    "INSERT INTO stage_runs (tenant_id, order_id, stage, attempt, started_at,"
                    " finished_at, outcome) VALUES (:t, :o, :s, :a, :f, :f, :oc)"
                ),
                {
                    "t": tenant_id,
                    "o": order_id,
                    "s": stage,
                    "a": attempt,
                    "f": finished_at,
                    "oc": outcome,
                },
            )


def stats(engine: Engine, tenant_id: UUID, today: date = TODAY):  # noqa: ANN201
    with tenant_session(engine, tenant_id) as session:
        return build_stats(session, today)


def test_today_in_jst_crosses_utc_midnight() -> None:
    assert today_in_jst(datetime(2026, 12, 2, 14, 59, tzinfo=UTC)) == date(2026, 12, 2)
    assert today_in_jst(datetime(2026, 12, 2, 15, 0, tzinfo=UTC)) == date(2026, 12, 3)


def test_stats_counts_today_in_jst(
    app_engine: Engine, operator_engine: Engine, make_tenant: MakeTenant
) -> None:
    t = make_tenant("stats")
    one = timedelta(seconds=1)
    add_order(operator_engine, t, received_at=JST_MIDNIGHT - one)  # 前日の 23:59:59（JST）
    add_order(operator_engine, t, received_at=JST_MIDNIGHT, source="upload")  # ちょうど 0 時
    add_order(operator_engine, t, received_at=JST_MIDNIGHT + timedelta(hours=5), source="email")
    add_order(operator_engine, t, received_at=JST_MIDNIGHT + timedelta(hours=24) - one)
    add_order(operator_engine, t, received_at=JST_MIDNIGHT + timedelta(hours=24))  # 翌日の 0 時

    doc = stats(app_engine, t)
    assert (doc.date, doc.received, doc.receivedUpload, doc.receivedEmail) == (
        "2026-12-03",
        3,
        2,
        1,
    )


def test_stats_rates_null_when_nothing_confirmed(
    app_engine: Engine, operator_engine: Engine, make_tenant: MakeTenant
) -> None:
    t = make_tenant("stats")
    add_order(operator_engine, t, received_at=JST_MIDNIGHT, status="awaiting_approval")
    doc = stats(app_engine, t)
    assert doc.received == 1
    assert doc.noEditApprovalRate is None
    assert doc.avgSeconds is None
    empty = stats(app_engine, make_tenant("empty"))
    assert (empty.received, empty.noEditApprovalRate, empty.avgSeconds) == (0, None, None)


def test_stats_no_edit_rate_counts_orders_confirmed_today(
    app_engine: Engine, operator_engine: Engine, make_tenant: MakeTenant
) -> None:
    t = make_tenant("stats")
    old = JST_MIDNIGHT - timedelta(days=3)
    noon = JST_MIDNIGHT + timedelta(hours=12)
    for edited in (False, False, True):
        add_order(
            operator_engine,
            t,
            received_at=old,  # 受信は昨日以前でも、今日確定したものは数える
            status="confirmed",
            human_edited=edited,
            confirmed_at=noon,
        )
    add_order(  # 昨日確定
        operator_engine,
        t,
        received_at=old,
        status="confirmed",
        confirmed_at=JST_MIDNIGHT - timedelta(seconds=1),
    )
    add_order(  # confirmed_at が未記入（段2では Task 8 まで書かれない）
        operator_engine, t, received_at=old, status="confirmed"
    )
    assert stats(app_engine, t).noEditApprovalRate == pytest.approx(2 / 3)


def test_stats_avg_seconds_from_receipt_to_first_reply_commit(
    app_engine: Engine, operator_engine: Engine, make_tenant: MakeTenant
) -> None:
    t = make_tenant("stats")
    r = JST_MIDNIGHT + timedelta(hours=9)
    s = timedelta(seconds=1)
    add_order(  # 最初の committed だけ数える（遅い committed・早い discarded・別の段階は数えない）
        operator_engine,
        t,
        received_at=r,
        other_runs=(
            ("reply", "discarded", r + 10 * s),
            ("reply", "committed", r + 60 * s),
            ("reply", "committed", r + 500 * s),
            ("allocation", "committed", r + 5 * s),
        ),
    )
    add_order(operator_engine, t, received_at=r, reply_committed_at=r + timedelta(seconds=120))
    add_order(operator_engine, t, received_at=r)  # 回答の段階がまだ
    add_order(  # 昨日受信
        operator_engine,
        t,
        received_at=JST_MIDNIGHT - timedelta(hours=1),
        reply_committed_at=JST_MIDNIGHT + timedelta(hours=1),
    )
    assert stats(app_engine, t).avgSeconds == pytest.approx(90.0)


def test_sweep_writes_stats_per_tenant(world: World, make_tenant: MakeTenant) -> None:
    world.upload()
    other = make_tenant("other")  # 注文のない別の会社にも書く
    world.sweep()
    own = world.summaries.stats[world.tenant_id]
    assert own.date == today_in_jst(world.clock.now()).isoformat()
    assert own.received == 1
    assert own.receivedUpload == 1
    assert world.summaries.stats[other].received == 0


def test_build_stats_failure_does_not_block_sweep(
    world: World, monkeypatch: pytest.MonkeyPatch
) -> None:
    world.upload()
    with pytest.raises(SimulatedCrash):
        world.deliver_next(crash_at="after_claim")
    world.clock.advance(LEASE_SECONDS[Stage.intake] + 1)

    def boom(session: object, today: object) -> None:
        raise RuntimeError("stats query failed")

    monkeypatch.setattr("juhacchu.pipeline.sweeper.build_stats", boom)
    report = world.sweep()
    assert report.requeued >= 1
    assert world.tenant_id not in world.summaries.stats


def test_stats_failure_does_not_block_sweep(world: World) -> None:
    world.upload()
    with pytest.raises(SimulatedCrash):
        world.deliver_next(crash_at="after_claim")
    world.clock.advance(LEASE_SECONDS[Stage.intake] + 1)

    def boom(tenant_id: UUID, doc: object) -> None:
        raise RuntimeError("firestore down")

    world.summaries.put_stats = boom  # type: ignore[method-assign,assignment]
    report = world.sweep()  # 例外を出さず、期限切れの登録し直しは行う
    assert report.requeued >= 1


def own_tasks(world: World) -> int:
    own = str(world.tenant_id)  # DB は他のテストと共有（他社の task も同じ queue に入る）
    return sum(1 for t in world.queue.tasks if t.payload.get("tenant_id") == own)


def test_sweep_writes_stats_after_requeue_and_dispatch(world: World) -> None:
    world.upload()
    with pytest.raises(SimulatedCrash):
        world.deliver_next(crash_at="after_claim")
    world.clock.advance(LEASE_SECONDS[Stage.intake] + 1)
    before = own_tasks(world)
    sent_when_stats_written: list[int] = []
    real = world.summaries.put_stats

    def spy(tenant_id: UUID, doc: object) -> None:
        if tenant_id == world.tenant_id:
            sent_when_stats_written.append(own_tasks(world))
        real(tenant_id, doc)  # type: ignore[arg-type]

    world.summaries.put_stats = spy  # type: ignore[method-assign,assignment]
    world.sweep()
    assert sent_when_stats_written == [before + 1]  # 登録し直したタスクを送った後に書く
