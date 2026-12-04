"""段1の合格条件（設計書7.4）: worker を2か所で強制的に止めても、注文が自動で再開して
最後まで進み、各段階の確定が1回だけになる。

「仮引当が1回分だけ残る」は、本物の在庫係を在庫の段階の2か所（受け取りの直後・書き込みの
確定の直後）で止めて確かめる。
"""

from dataclasses import replace
from uuid import UUID

import pytest
from conftest import World
from sqlalchemy import Engine, text

from juhacchu.pipeline.build import build_handlers
from juhacchu.pipeline.runner import MAX_STAGE_ATTEMPTS, CrashPoint
from juhacchu.pipeline.stages import LEASE_SECONDS, Stage
from juhacchu.pipeline.sweeper import STALE_QUEUED_SECONDS
from juhacchu.testing.fakes import RecordedTask, ScriptedLlm, SimulatedCrash

ONCE_EACH = {s: 1 for s in ["intake", "extraction", "matching", "allocation", "reply"]}


def own_tasks(world: World, stage: str) -> list[RecordedTask]:
    """この注文の task だけ（見回りは DB に残る他のテストの注文の task も送る）。"""
    prefix = f"{world.order_id}-"
    return [t for t in world.queue.tasks_for_stage(stage) if t.task_name.startswith(prefix)]


def test_recovers_from_crash_after_claim(world: World) -> None:
    # (a) 受け取りで processing を書いた直後に落ちる
    world.upload()
    with pytest.raises(SimulatedCrash):
        world.deliver_next(crash_at="after_claim")
    world.clock.advance(181)  # intake の期限(180秒)を過ぎる
    world.redeliver_and_sweep_until_idle()
    # 落ちた配信は失われた扱いなので、再開は見回りの登録し直し（intake の試行2）から起きる
    assert [t.task_name for t in own_tasks(world, "intake")] == [
        f"{world.order_id}-intake-1",
        f"{world.order_id}-intake-2",
    ]
    o = world.order()
    assert (o.stage, o.status) == ("done", "awaiting_approval")
    assert world.committed_count_per_stage() == ONCE_EACH


def test_recovers_from_crash_after_commit_before_dispatch(world: World) -> None:
    # (b) 書き込みを確定した直後、outbox を送る前に落ちる
    world.upload()
    with pytest.raises(SimulatedCrash):
        world.deliver_next(crash_at="after_commit")
    assert own_tasks(world, "extraction") == []  # まだ送られていない
    world.sweep()  # 見回りが送り残しを送る
    assert len(own_tasks(world, "extraction")) == 1
    world.redeliver_and_sweep_until_idle()
    assert world.order().status == "awaiting_approval"
    assert world.committed_count_per_stage() == ONCE_EACH


def test_queue_outage_keeps_order_queued_and_it_completes_after_recovery(world: World) -> None:
    """Cloud Tasks に登録できない状態が長く続いても（試行の上限 × 見回りの間隔より長く）、注文は
    `queued` のまま待ち、試行番号も進まない。直ったら最後まで進み、各段階の確定は1回だけ。"""
    world.queue.fail = True
    world.upload()
    for _ in range(MAX_STAGE_ATTEMPTS + 1):
        world.clock.advance(STALE_QUEUED_SECONDS + 1)
        world.sweep()
        o = world.order()
        assert (o.stage, o.status) == ("intake", "queued")
    assert world.committed_count_per_stage() == {}

    world.queue.fail = False
    world.redeliver_and_sweep_until_idle()

    assert [t.task_name for t in own_tasks(world, "intake")] == [f"{world.order_id}-intake-1"]
    o = world.order()
    assert (o.stage, o.status) == ("done", "awaiting_approval")
    assert world.committed_count_per_stage() == ONCE_EACH


# ---- 在庫係で落ちる（仮引当が1回分だけ残る） ----


def _reach_allocation(world: World, db: Engine) -> None:
    """在庫係を本物にし、在庫品2行（10個・5個。在庫は各20個）の注文を在庫の段階まで進める。"""
    world.deps = replace(
        world.deps,
        handlers={
            **world.deps.handlers,
            Stage.allocation: build_handlers(world.deps, ScriptedLlm())[Stage.allocation],
        },
    )
    world.upload()
    for _ in range(3):  # 受付・読取・照合（素通り）
        world.clock.advance(1)
        assert world.deliver_next() == "committed"
    assert (world.order().stage, world.order().status) == ("allocation", "queued")
    t, o = world.tenant_id, world.order_id
    with db.begin() as c:
        for n, quantity in ((1, 10), (2, 5)):
            product = c.execute(
                text(
                    "INSERT INTO products (tenant_id, code, name, unit, kind)"
                    " VALUES (:t, :c, :n, '個', 'stock') RETURNING id"
                ),
                {"t": t, "c": f"{o.hex[:8]}-{n}", "n": f"部品{n}"},
            ).scalar_one()
            c.execute(
                text(
                    "INSERT INTO inventory (tenant_id, product_id, on_hand, as_of)"
                    " VALUES (:t, :p, 20, now())"
                ),
                {"t": t, "p": product},
            )
            c.execute(
                text(
                    "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name, quantity,"
                    " unit, product_id) VALUES (:t, :o, :n, '部品', :q, '個', :p)"
                ),
                {"t": t, "o": o, "n": n, "q": quantity, "p": product},
            )


def _allocations(db: Engine, order_id: UUID) -> list[tuple[int, int, bool]]:
    """その注文の仮引当の全行（行番号, 数量, 有効か）。"""
    with db.connect() as c:
        rows = c.execute(
            text(
                "SELECT l.line_no, a.quantity, a.cleared_at IS NULL FROM allocations a"
                " JOIN order_lines l ON l.id = a.order_line_id"
                " WHERE a.order_id = :o ORDER BY a.cleared_at NULLS FIRST, l.line_no"
            ),
            {"o": order_id},
        ).all()
    return [(n, q, active) for n, q, active in rows]


@pytest.mark.parametrize("crash_at", ["after_claim", "after_commit"])
def test_allocation_crash_recovers_with_one_set_of_allocations(
    world: World, operator_engine: Engine, crash_at: CrashPoint
) -> None:
    _reach_allocation(world, operator_engine)
    world.clock.advance(1)
    with pytest.raises(SimulatedCrash):
        world.deliver_next(crash_at=crash_at)
    world.clock.advance(LEASE_SECONDS[Stage.allocation] + 1)

    world.redeliver_and_sweep_until_idle()

    o = world.order()
    assert (o.stage, o.status) == ("done", "awaiting_approval")
    assert world.committed_count_per_stage() == ONCE_EACH
    assert _allocations(operator_engine, world.order_id) == [(1, 10, True), (2, 5, True)]
