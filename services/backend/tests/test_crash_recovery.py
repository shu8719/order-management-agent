"""段1の合格条件（設計書7.4）: worker を2か所で強制的に止めても、注文が自動で再開して
最後まで進み、各段階の確定が1回だけになる。

設計書の「仮引当が1回分だけ残る」は、仮引当を作る在庫係が段3で入るので、ここでは
「各段階の確定が1回だけ」で代える（段3で同じ2つのテストに仮引当の件数の確認を足す）。
"""

import pytest
from conftest import World

from juhacchu.pipeline.runner import MAX_STAGE_ATTEMPTS
from juhacchu.pipeline.sweeper import STALE_QUEUED_SECONDS
from juhacchu.testing.fakes import RecordedTask, SimulatedCrash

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
