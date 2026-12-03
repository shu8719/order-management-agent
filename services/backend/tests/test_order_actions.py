"""承認・差し戻し・再実行・まとめて承認（設計書7.2 規則2〜7、9章）。

api（承認など）と worker（段階・見回り）を `World` で同じ fake・時計・DB につなぎ、承認の後に
パイプラインが本当に再開・やり直しをすることまで確かめる。段階の handler は素通り
（止めたい段階だけ確認待ちにする handler に差し替える）。
"""

import threading
import time
from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import AuthHeaders, World
from sqlalchemy import Engine, Row, text

from juhacchu.auth.principal import Principal
from juhacchu.contract.api_schemas import ApproveRequest
from juhacchu.db.engine import tenant_session
from juhacchu.orders import actions as order_actions
from juhacchu.pipeline.build import build_handlers
from juhacchu.pipeline.handlers import StageContext, StageResult, passthrough
from juhacchu.pipeline.reply import ReplyOutput
from juhacchu.pipeline.runner import MAX_STAGE_ATTEMPTS, claim, commit_result
from juhacchu.pipeline.stages import LEASE_SECONDS, Stage
from juhacchu.pipeline.sweeper import STALE_QUEUED_SECONDS
from juhacchu.testing.fakes import ScriptedLlm, SimulatedCrash

REASON = "読取の確信度が低い項目があります。"


# ---- 舞台の準備 ----


def stop_at(world: World, stage: Stage, times: int = 1) -> None:
    """`stage` の最初の `times` 回を確認待ち（needs_review）で止める。"""
    calls = {"n": 0}

    def handler(ctx: StageContext) -> StageResult:
        calls["n"] += 1
        reasons = [REASON] if calls["n"] <= times else []
        return StageResult(output={}, review_reasons=reasons, progress_text=None)

    world.deps = replace(world.deps, handlers={**world.deps.handlers, stage: handler})


def drive(world: World) -> None:
    """届いている task を、なくなるまで配る（見回りはしない）。"""
    for _ in range(50):
        if not world.has_pending():
            return
        world.clock.advance(1)
        world.deliver_next()
    raise AssertionError("pipeline did not settle")


def add_lines(operator_engine: Engine, world: World, product_id: UUID | None = None) -> None:
    with operator_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name, quantity, unit,"
                " product_id) VALUES (:t, :o, 1, 'ボルト', 10, '個', :p),"
                " (:t, :o, 2, 'ナット', 5, '個', NULL)"
            ),
            {"t": world.tenant_id, "o": world.order_id, "p": product_id},
        )


def add_product(operator_engine: Engine, tenant_id: UUID) -> UUID:
    with operator_engine.begin() as c:
        return c.execute(
            text(
                "INSERT INTO products (tenant_id, code, name, unit, kind)"
                " VALUES (:t, :c, 'ボルト', '個', 'stock') RETURNING id"
            ),
            {"t": tenant_id, "c": uuid4().hex[:8]},
        ).scalar_one()


def insert_awaiting(
    operator_engine: Engine,
    tenant_id: UUID,
    *,
    ever_flagged: bool = False,
    human_edited: bool = False,
) -> UUID:
    """最終承認待ち（done・awaiting_approval・version 1）の注文を直接作る。"""
    with operator_engine.begin() as c:
        no = c.execute(
            text(
                "UPDATE tenants SET next_receipt_no = next_receipt_no + 1"
                " WHERE id = :t RETURNING next_receipt_no - 1"
            ),
            {"t": tenant_id},
        ).scalar_one()
        doc = c.execute(
            text(
                "INSERT INTO documents"
                " (tenant_id, source, storage_path, content_type, page_count, sha256)"
                " VALUES (:t, 'upload', 't/d/original.pdf', 'application/pdf', 1, :sha)"
                " RETURNING id"
            ),
            {"t": tenant_id, "sha": uuid4().hex},
        ).scalar_one()
        return c.execute(
            text(
                "INSERT INTO orders (tenant_id, receipt_no, document_id, stage, status,"
                " ever_flagged, human_edited)"
                " VALUES (:t, :r, :d, 'done', 'awaiting_approval', :f, :e) RETURNING id"
            ),
            {"t": tenant_id, "r": no, "d": doc, "f": ever_flagged, "e": human_edited},
        ).scalar_one()


def reviews(operator_engine: Engine, order_id: UUID) -> list[Row[Any]]:
    with operator_engine.connect() as c:
        return list(
            c.execute(
                text(
                    "SELECT user_id, action, changes, comment FROM reviews"
                    " WHERE order_id = :o ORDER BY created_at, id"
                ),
                {"o": order_id},
            ).all()
        )


def task_names(operator_engine: Engine, order_id: UUID) -> list[str]:
    with operator_engine.connect() as c:
        return list(
            c.execute(
                text(
                    "SELECT task_name FROM outbox WHERE order_id = :o AND kind = 'task'"
                    " ORDER BY created_at, id"
                ),
                {"o": order_id},
            ).scalars()
        )


def floors(operator_engine: Engine, order_id: UUID) -> dict[str, int]:
    with operator_engine.connect() as c:
        return dict(
            c.execute(
                text("SELECT attempt_floors FROM orders WHERE id = :o"), {"o": order_id}
            ).scalar_one()
        )


def approve(world: World, *, lines: list[dict[str, Any]] | None = None, header: Any = None):
    body = {"version": world.order().version, "line_edits": lines or [], "header_edit": header}
    return world.post(f"/orders/{world.order_id}/approve", body)


def messages(world: World) -> list[tuple[str, str]]:
    return [
        (a.agentId, a.message)
        for (t, _), a in world.summaries.activities.items()
        if t == world.tenant_id and a.orderId == str(world.order_id)
    ]


# ---- 途中の承認（needs_review → 再開） ----


def test_approve_at_intake_resumes_extraction(world: World, operator_engine: Engine) -> None:
    stop_at(world, Stage.intake)
    world.upload()
    drive(world)
    assert (world.order().stage, world.order().status) == ("intake", "needs_review")
    # 取引先を直しても、受付の次（読取）は照合より前なので、読取から再開する
    customer = _customer(operator_engine, world.tenant_id)

    r = approve(world, header={"customer_id": str(customer)})

    assert r.status_code == 200, r.text
    body = r.json()
    assert body["outcome"] == "resumed"
    assert (body["order"]["stage"], body["order"]["status"]) == ("extraction", "queued")
    assert body["order"]["customer"]["id"] == str(customer)
    assert task_names(operator_engine, world.order_id)[-1] == f"{world.order_id}-extraction-1"
    drive(world)
    o = world.order()
    assert (o.stage, o.status) == ("done", "awaiting_approval")
    assert world.committed_count_per_stage()["extraction"] == 1


def _customer(operator_engine: Engine, tenant_id: UUID) -> UUID:
    with operator_engine.begin() as c:
        return c.execute(
            text(
                "INSERT INTO customers (tenant_id, code, name) VALUES (:t, :c, '山田商事')"
                " RETURNING id"
            ),
            {"t": tenant_id, "c": uuid4().hex[:8]},
        ).scalar_one()


def test_approve_needs_review_clears_reasons_keeps_ever_flagged(
    world: World, operator_engine: Engine
) -> None:
    stop_at(world, Stage.matching)
    world.upload()
    drive(world)
    before = world.order()
    assert (before.stage, before.status, before.review_reasons) == (
        "matching",
        "needs_review",
        [REASON],
    )
    r = approve(world)
    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "resumed"
    o = world.order()
    assert (o.stage, o.status, o.review_reasons, o.ever_flagged) == (
        "allocation",
        "queued",
        [],
        True,
    )
    assert o.version == before.version + 1
    assert o.human_edited is False
    assert [(x.user_id, x.action, x.changes) for x in reviews(operator_engine, o.id)] == [
        (world.uid, "approve", {})
    ]
    # 要約と活動は同じトランザクションで outbox に書かれ、すぐ送られる
    summary = world.summaries.summaries[(world.tenant_id, o.id)]
    assert (summary.status, summary.version) == ("queued", o.version)
    no = o.receipt_no
    assert ("manager", f"#{no} を{world.uid}さんが承認しました") in messages(world)

    drive(world)
    o = world.order()
    assert (o.stage, o.status, o.ever_flagged) == ("done", "awaiting_approval", True)
    assert world.summaries.summaries[(world.tenant_id, o.id)].batchApprovable is False


def test_resume_after_four_runs_is_not_failed_by_cap(world: World, operator_engine: Engine) -> None:
    """人が再開するたびに試行を数え直す。同じ段階を上限より多くやり直しても failed にならない。"""
    stop_at(world, Stage.allocation, times=MAX_STAGE_ATTEMPTS + 1)
    world.upload()
    drive(world)
    add_lines(operator_engine, world)
    for n in range(MAX_STAGE_ATTEMPTS):
        r = approve(world, lines=[{"line_no": 1, "quantity": 11 + n}])
        assert r.status_code == 200, r.text
        assert r.json()["outcome"] == "resumed"
        drive(world)
        o = world.order()
        assert (o.stage, o.status) == ("allocation", "needs_review"), n
    assert world.committed_count_per_stage()["allocation"] == MAX_STAGE_ATTEMPTS + 1
    assert floors(operator_engine, world.order_id)["allocation"] == MAX_STAGE_ATTEMPTS


# ---- 最終承認（awaiting_approval） ----


def test_approve_awaiting_without_edits_confirms(world: World, operator_engine: Engine) -> None:
    world.upload()
    drive(world)
    before = world.order()
    tasks_before = task_names(operator_engine, before.id)

    r = approve(world)

    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "confirmed"
    assert r.json()["order"]["status"] == "confirmed"
    o = world.order()
    assert (o.stage, o.status, o.confirmed_by, o.confirmed_at) == (
        "done",
        "confirmed",
        world.uid,
        world.clock.now(),
    )
    assert (o.version, o.human_edited) == (before.version + 1, False)
    assert task_names(operator_engine, o.id) == tasks_before
    assert world.summaries.summaries[(world.tenant_id, o.id)].status == "confirmed"


def test_approve_awaiting_with_name_only_edit_confirms_and_marks_edited(
    world: World, operator_engine: Engine
) -> None:
    world.upload()
    drive(world)
    add_lines(operator_engine, world, add_product(operator_engine, world.tenant_id))

    r = approve(world, lines=[{"line_no": 1, "raw_name": "六角ボルト"}])

    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "confirmed"
    o = world.order()
    assert (o.status, o.human_edited) == ("confirmed", True)
    lines = {ln["line_no"]: ln for ln in r.json()["order"]["lines"]}
    assert lines[1]["raw_name"] == "六角ボルト"
    [review] = reviews(operator_engine, o.id)
    assert review.action == "approve"
    assert review.changes == {
        "lines": [{"line_no": 1, "raw_name": {"before": "ボルト", "after": "六角ボルト"}}]
    }


# ---- 回答の下書きに出る項目（回答納期・注文番号）を直す（設計書17章） ----

REPLY1 = '{"subject": "ご注文の受注確認", "body": "一回目の本文"}'
REPLY2 = '{"subject": "ご注文の受注確認（訂正）", "body": "二回目の本文"}'


def _real_reply(world: World, operator_engine: Engine) -> ScriptedLlm:
    """回答係を本物にし（応答は REPLY1・REPLY2 の順）、明細2行の注文を最終承認待ちにする。"""
    llm = ScriptedLlm()
    llm.add(world.deps.settings.reply_model, ReplyOutput, REPLY1, REPLY2)
    world.deps = replace(
        world.deps,
        handlers={**world.deps.handlers, Stage.reply: build_handlers(world.deps, llm)[Stage.reply]},
    )
    world.upload()
    for _ in range(4):  # 受付・読取・照合・在庫（素通り）
        world.clock.advance(1)
        assert world.deliver_next() == "committed"
    add_lines(operator_engine, world, add_product(operator_engine, world.tenant_id))
    drive(world)
    assert world.order().status == "awaiting_approval"
    assert _draft(operator_engine, world.order_id) == "件名: ご注文の受注確認\n\n一回目の本文"
    return llm


def _draft(operator_engine: Engine, order_id: UUID) -> str | None:
    with operator_engine.connect() as c:
        return c.execute(
            text("SELECT body FROM reply_drafts WHERE order_id = :o"), {"o": order_id}
        ).scalar_one_or_none()


@pytest.mark.parametrize(
    ("lines", "header", "in_prompt"),
    [
        pytest.param(
            [{"line_no": 1, "reply_date": "2026-12-24"}], None, "2026年12月24日", id="reply_date"
        ),
        pytest.param([], {"order_number": "PO-9"}, "注文番号: PO-9", id="order_number"),
    ],
)
def test_reply_field_edit_on_awaiting_reruns_the_reply_clerk(
    world: World,
    operator_engine: Engine,
    lines: list[dict[str, Any]],
    header: Any,
    in_prompt: str,
) -> None:
    """最終承認待ちで回答納期・注文番号を直すと、古い文面のまま確定させず、回答係からやり直す。"""
    llm = _real_reply(world, operator_engine)

    r = approve(world, lines=lines, header=header)

    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "recomputing"
    o = world.order()
    assert (o.stage, o.status, o.human_edited, o.confirmed_at) == ("reply", "queued", True, None)
    assert task_names(operator_engine, o.id)[-1] == f"{o.id}-reply-2"
    [review] = reviews(operator_engine, o.id)
    assert review.changes == (
        {"header": {"order_number": {"before": None, "after": "PO-9"}}}
        if header
        else {"lines": [{"line_no": 1, "reply_date": {"before": None, "after": "2026-12-24"}}]}
    )

    drive(world)

    o = world.order()
    assert (o.stage, o.status) == ("done", "awaiting_approval")
    assert world.committed_count_per_stage()["reply"] == 2
    assert world.committed_count_per_stage()["allocation"] == 1
    assert in_prompt in llm.calls[-1].prompt
    assert _draft(operator_engine, o.id) == "件名: ご注文の受注確認（訂正）\n\n二回目の本文"


def test_approve_with_product_choice_locks_the_line(world: World, operator_engine: Engine) -> None:
    """人が承認で品番を選んだ・変えた明細は `product_locked`（照合係が上書きしない）。"""
    world.upload()
    drive(world)
    first = add_product(operator_engine, world.tenant_id)
    add_lines(operator_engine, world, first)
    with operator_engine.begin() as c:
        c.execute(
            text(
                "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name, quantity,"
                " product_id) VALUES (:t, :o, 3, 'ピン', 1, :p)"
            ),
            {"t": world.tenant_id, "o": world.order_id, "p": first},
        )
    chosen = add_product(operator_engine, world.tenant_id)

    r = approve(
        world,
        lines=[
            {"line_no": 1, "product_id": str(chosen)},  # 変えた
            {"line_no": 2, "product_id": str(chosen)},  # 選んだ
            {"line_no": 3, "product_id": str(first), "quantity": 2},  # 品番は同じ
        ],
    )

    assert r.status_code == 200, r.text
    with operator_engine.connect() as c:
        locked = c.execute(
            text(
                "SELECT line_no, product_locked FROM order_lines WHERE order_id = :o"
                " ORDER BY line_no"
            ),
            {"o": world.order_id},
        ).all()
    assert [tuple(row) for row in locked] == [(1, True), (2, True), (3, False)]


def test_approve_awaiting_with_quantity_edit_recomputes_from_allocation(
    world: World, operator_engine: Engine
) -> None:
    world.upload()
    drive(world)
    add_lines(operator_engine, world)

    r = approve(world, lines=[{"line_no": 1, "quantity": 12}])

    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "recomputing"
    o = world.order()
    assert (o.stage, o.status, o.human_edited, o.confirmed_at) == (
        "allocation",
        "queued",
        True,
        None,
    )
    # 在庫から回答までの各段階を数え直す（それぞれ1回ずつ動いた後）
    assert floors(operator_engine, o.id) == {"allocation": 1, "reply": 1}
    assert task_names(operator_engine, o.id)[-1] == f"{o.id}-allocation-2"

    drive(world)
    o = world.order()
    assert (o.stage, o.status) == ("done", "awaiting_approval")
    assert world.committed_count_per_stage()["allocation"] == 2
    assert world.committed_count_per_stage()["reply"] == 2
    assert world.committed_count_per_stage()["matching"] == 1


# ---- 仮引当（設計書7.2 規則5・7、11.5） ----


def _allocate_two_lines(world: World, operator_engine: Engine) -> tuple[UUID, UUID]:
    """在庫係を本物にし、在庫品2行（10個・5個。在庫は各20個）を引き当てて最終承認待ちにする。"""
    world.deps = replace(
        world.deps,
        handlers={
            **world.deps.handlers,
            Stage.allocation: build_handlers(world.deps, ScriptedLlm())[Stage.allocation],
        },
    )
    bolt, nut = (
        add_product(operator_engine, world.tenant_id),
        add_product(operator_engine, world.tenant_id),
    )
    with operator_engine.begin() as c:
        for p in (bolt, nut):
            c.execute(
                text(
                    "INSERT INTO inventory (tenant_id, product_id, on_hand, as_of)"
                    " VALUES (:t, :p, 20, now())"
                ),
                {"t": world.tenant_id, "p": p},
            )
    world.upload()
    for _ in range(3):  # 受付・読取・照合（素通り）
        world.clock.advance(1)
        assert world.deliver_next() == "committed"
    add_lines(operator_engine, world, bolt)
    with operator_engine.begin() as c:
        c.execute(
            text("UPDATE order_lines SET product_id = :p WHERE order_id = :o AND line_no = 2"),
            {"p": nut, "o": world.order_id},
        )
    drive(world)
    assert (world.order().status, active_allocations(operator_engine, world.order_id)) == (
        "awaiting_approval",
        [(1, 10), (2, 5)],
    )
    return bolt, nut


def active_allocations(operator_engine: Engine, order_id: UUID) -> list[tuple[int, int]]:
    """その注文の有効な仮引当（行番号, 数量）。"""
    with operator_engine.connect() as c:
        rows = c.execute(
            text(
                "SELECT l.line_no, a.quantity FROM allocations a"
                " JOIN order_lines l ON l.id = a.order_line_id"
                " WHERE a.order_id = :o AND a.cleared_at IS NULL ORDER BY l.line_no"
            ),
            {"o": order_id},
        ).all()
    return [(n, q) for n, q in rows]


def line_outcomes(operator_engine: Engine, order_id: UUID) -> list[str | None]:
    """明細ごとの在庫係の結果（行番号の順）。"""
    with operator_engine.connect() as c:
        return list(
            c.execute(
                text(
                    "SELECT allocation_outcome FROM order_lines WHERE order_id = :o"
                    " ORDER BY line_no"
                ),
                {"o": order_id},
            ).scalars()
        )


def cleared_count(operator_engine: Engine, order_id: UUID) -> int:
    with operator_engine.connect() as c:
        return c.execute(
            text("SELECT count(*) FROM allocations WHERE order_id = :o AND cleared_at IS NOT NULL"),
            {"o": order_id},
        ).scalar_one()


def test_reject_releases_allocations(world: World, operator_engine: Engine) -> None:
    _allocate_two_lines(world, operator_engine)

    r = world.post(
        f"/orders/{world.order_id}/reject",
        {"version": world.order().version, "reason": "取引先から取り消しの連絡"},
    )

    assert r.status_code == 200, r.text
    assert active_allocations(operator_engine, world.order_id) == []
    assert cleared_count(operator_engine, world.order_id) == 2  # 1回ずつだけ戻した
    with operator_engine.connect() as c:
        cleared_at = c.execute(
            text("SELECT DISTINCT cleared_at FROM allocations WHERE order_id = :o"),
            {"o": world.order_id},
        ).scalar_one()
    assert cleared_at == world.clock.now()
    assert [ln["allocated_quantity"] for ln in r.json()["lines"]] == [None, None]
    # 戻した明細の在庫係の結果も消す（差し戻した注文を「足りない」と見せない）
    assert [ln["allocation_outcome"] for ln in r.json()["lines"]] == [None, None]
    assert line_outcomes(operator_engine, world.order_id) == [None, None]


def test_recompute_releases_then_reallocates(world: World, operator_engine: Engine) -> None:
    _allocate_two_lines(world, operator_engine)
    detail = world.get(f"/orders/{world.order_id}").json()
    assert [ln["allocated_quantity"] for ln in detail["lines"]] == [10, 5]
    assert [ln["allocation_outcome"] for ln in detail["lines"]] == ["allocated", "allocated"]

    r = approve(world, lines=[{"line_no": 1, "quantity": 18}])

    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "recomputing"
    # 直した明細の古い仮引当は、その場で戻す（ほかの注文が引き当てられる数が増える）。
    # 直していない明細の仮引当は、在庫係が引き当て直すまで持っておく
    assert active_allocations(operator_engine, world.order_id) == [(2, 5)]
    assert cleared_count(operator_engine, world.order_id) == 1
    # 直した明細だけ、在庫係の結果を消す
    assert line_outcomes(operator_engine, world.order_id) == [None, "allocated"]

    drive(world)

    assert world.order().status == "awaiting_approval"
    # 古い 10 個を戻してあるので、在庫 20 個から 18 個を引き当て直せる
    assert active_allocations(operator_engine, world.order_id) == [(1, 18), (2, 5)]
    assert cleared_count(operator_engine, world.order_id) == 2
    detail = world.get(f"/orders/{world.order_id}").json()
    assert [ln["allocated_quantity"] for ln in detail["lines"]] == [18, 5]
    assert [ln["allocation_outcome"] for ln in detail["lines"]] == ["allocated", "allocated"]


def test_approve_customer_edit_recomputes_from_matching(
    world: World, operator_engine: Engine
) -> None:
    world.upload()
    drive(world)
    r = approve(world, header={"customer_id": str(_customer(operator_engine, world.tenant_id))})
    assert r.json()["outcome"] == "recomputing"
    assert world.order().stage == "matching"


def test_customer_edit_restarting_at_matching_clears_allocation_state(
    world: World, operator_engine: Engine
) -> None:
    """在庫より前（照合）からやり直すと、仮引当と在庫係の結果をその場ですべて消す。照合で止まった
    注文に、前の在庫係の「引当済み」や仮引当を残さない。"""
    _allocate_two_lines(world, operator_engine)
    stop_at(world, Stage.matching)

    r = approve(world, header={"customer_id": str(_customer(operator_engine, world.tenant_id))})

    assert r.json()["outcome"] == "recomputing"
    assert active_allocations(operator_engine, world.order_id) == []
    assert line_outcomes(operator_engine, world.order_id) == [None, None]
    drive(world)
    o = world.order()
    assert (o.stage, o.status) == ("matching", "needs_review")
    assert active_allocations(operator_engine, world.order_id) == []
    detail = world.get(f"/orders/{world.order_id}").json()
    assert [ln["allocation_outcome"] for ln in detail["lines"]] == [None, None]
    assert [ln["allocated_quantity"] for ln in detail["lines"]] == [None, None]


# ---- 版番号・状態・入力の誤り ----


def test_double_approve_second_gets_409_and_no_extra_task(
    world: World, operator_engine: Engine
) -> None:
    stop_at(world, Stage.matching)
    world.upload()
    drive(world)
    version = world.order().version
    body: dict[str, object] = {"version": version, "line_edits": []}

    first = world.post(f"/orders/{world.order_id}/approve", body)
    tasks = task_names(operator_engine, world.order_id)
    second = world.post(f"/orders/{world.order_id}/approve", body)

    assert first.status_code == 200
    assert second.status_code == 409
    assert second.json() == {"code": "version_conflict", "current_version": version + 1}
    assert task_names(operator_engine, world.order_id) == tasks
    assert len(reviews(operator_engine, world.order_id)) == 1


def test_approve_processing_order_is_409_invalid_state(world: World) -> None:
    world.upload()
    engine = world.deps.engine
    assert engine is not None
    claim(engine, world.tenant_id, world.order_id, Stage.intake, world.clock.now())
    o = world.order()
    assert o.status == "processing"
    r = approve(world)
    assert r.status_code == 409
    assert r.json() == {"code": "invalid_state", "current_version": o.version}
    assert world.order().version == o.version


def test_approve_unknown_line_is_422(world: World, operator_engine: Engine) -> None:
    world.upload()
    drive(world)
    add_lines(operator_engine, world)
    version = world.order().version
    r = approve(world, lines=[{"line_no": 9, "quantity": 1}])
    assert r.status_code == 422
    assert world.order().version == version


def test_approve_with_other_tenant_product_is_422(
    world: World, operator_engine: Engine, make_tenant: Any
) -> None:
    world.upload()
    drive(world)
    add_lines(operator_engine, world)
    theirs = add_product(operator_engine, make_tenant("other"))
    r = approve(world, lines=[{"line_no": 2, "product_id": str(theirs)}])
    assert r.status_code == 422
    assert world.order().status == "awaiting_approval"


@pytest.mark.parametrize("quantity", [0, -1, 2**31])
def test_approve_with_out_of_range_quantity_is_422(
    world: World, operator_engine: Engine, quantity: int
) -> None:
    world.upload()
    drive(world)
    add_lines(operator_engine, world)
    r = approve(world, lines=[{"line_no": 1, "quantity": quantity}])
    assert r.status_code == 422


# ---- 差し戻し ----


def test_reject_requires_reason_and_ends_order(world: World, operator_engine: Engine) -> None:
    stop_at(world, Stage.matching)
    world.upload()
    drive(world)
    version = world.order().version
    url = f"/orders/{world.order_id}/reject"

    assert world.post(url, {"version": version, "reason": "  \n"}).status_code == 422
    assert world.post(url, {"version": version - 1, "reason": "重複"}).status_code == 409
    r = world.post(url, {"version": version, "reason": "重複した注文です"})

    assert r.status_code == 200, r.text
    assert r.json()["status"] == "rejected"
    o = world.order()
    assert (o.status, o.version, o.lease_until) == ("rejected", version + 1, None)
    [review] = reviews(operator_engine, o.id)
    assert (review.user_id, review.action, review.comment) == (
        world.uid,
        "reject",
        "重複した注文です",
    )
    assert ("manager", f"#{o.receipt_no} を{world.uid}さんが差し戻しました") in messages(world)
    # 差し戻した注文は終わり。承認も再実行もできない
    again = approve(world)
    assert (again.status_code, again.json()["code"]) == (409, "invalid_state")
    assert world.post(f"/orders/{world.order_id}/retry").status_code == 409


def test_reject_processing_order_is_409(world: World) -> None:
    world.upload()
    r = world.post(
        f"/orders/{world.order_id}/reject", {"version": world.order().version, "reason": "x"}
    )
    assert (r.status_code, r.json()["code"]) == (409, "invalid_state")


# ---- 再実行 ----


def _fail_by_attempt_cap(world: World) -> None:
    """受付が受け取った直後に落ち続け、試行の上限で failed になる。"""
    world.upload()
    for _ in range(MAX_STAGE_ATTEMPTS):
        with pytest.raises(SimulatedCrash):
            world.deliver_next(crash_at="after_claim")
        world.clock.advance(LEASE_SECONDS[Stage.intake] + 1)
        world.sweep()
    assert world.order().status == "failed"


def test_retry_failed_order_runs_again_after_attempt_cap(
    world: World, operator_engine: Engine
) -> None:
    _fail_by_attempt_cap(world)
    version = world.order().version

    r = world.post(f"/orders/{world.order_id}/retry")

    assert r.status_code == 200, r.text
    assert (r.json()["stage"], r.json()["status"]) == ("intake", "queued")
    o = world.order()
    assert o.version == version + 1
    assert floors(operator_engine, o.id)["intake"] == MAX_STAGE_ATTEMPTS
    attempt = MAX_STAGE_ATTEMPTS + 1
    assert task_names(operator_engine, o.id)[-1] == f"{o.id}-intake-{attempt}"
    assert [(x.action, x.user_id) for x in reviews(operator_engine, o.id)] == [("retry", world.uid)]
    assert ("manager", f"#{o.receipt_no} を{world.uid}さんが再実行しました") in messages(world)

    world.redeliver_and_sweep_until_idle()
    o = world.order()
    assert (o.stage, o.status) == ("done", "awaiting_approval")
    assert world.committed_count_per_stage()["intake"] == 1


def test_retry_only_when_failed(world: World) -> None:
    stop_at(world, Stage.matching)
    world.upload()
    drive(world)
    r = world.post(f"/orders/{world.order_id}/retry")
    assert r.status_code == 409
    assert r.json() == {"code": "invalid_state", "current_version": world.order().version}


# ---- まとめて承認 ----


def test_batch_approve_skips_flagged_edited_and_stale(
    world: World, operator_engine: Engine, make_tenant: Any
) -> None:
    t = world.tenant_id
    clean = insert_awaiting(operator_engine, t)
    flagged = insert_awaiting(operator_engine, t, ever_flagged=True)
    edited = insert_awaiting(operator_engine, t, human_edited=True)
    stale = insert_awaiting(operator_engine, t)
    missing = uuid4()
    theirs = insert_awaiting(operator_engine, make_tenant("other"))

    r = world.post(
        "/orders/approve-batch",
        {
            "items": [
                {"order_id": str(clean), "version": 1},
                {"order_id": str(flagged), "version": 1},
                {"order_id": str(edited), "version": 1},
                {"order_id": str(stale), "version": 0},
                {"order_id": str(missing), "version": 1},
                {"order_id": str(theirs), "version": 1},
            ]
        },
    )

    assert r.status_code == 200, r.text
    assert r.json() == {
        "confirmed": [str(clean)],
        "skipped": [
            {"order_id": str(flagged), "reason": "not_batch_approvable"},
            {"order_id": str(edited), "reason": "not_batch_approvable"},
            {"order_id": str(stale), "reason": "version_conflict"},
            {"order_id": str(missing), "reason": "not_found"},
            {"order_id": str(theirs), "reason": "not_found"},
        ],
    }
    with operator_engine.connect() as c:
        rows = dict(
            c.execute(
                text("SELECT id, status FROM orders WHERE id IN (:a, :b, :c, :d, :e)"),
                {"a": clean, "b": flagged, "c": edited, "d": stale, "e": theirs},
            ).all()
        )
        confirmed_by = c.execute(
            text("SELECT confirmed_by FROM orders WHERE id = :a"), {"a": clean}
        ).scalar_one()
    assert rows == {
        clean: "confirmed",
        flagged: "awaiting_approval",
        edited: "awaiting_approval",
        stale: "awaiting_approval",
        theirs: "awaiting_approval",
    }
    assert confirmed_by == world.uid
    assert [x.action for x in reviews(operator_engine, clean)] == ["approve"]
    assert world.summaries.summaries[(t, clean)].status == "confirmed"


# ---- 権限・会社 ----


def test_viewer_cannot_approve(
    world: World, api_client: httpx.Client, auth_headers: AuthHeaders
) -> None:
    world.upload()
    r = api_client.post(
        f"/orders/{world.order_id}/approve",
        json={"version": 1, "line_edits": []},
        headers=auth_headers("viewer"),
    )
    assert r.status_code == 403


def test_other_tenant_cannot_approve(
    world: World, api_client: httpx.Client, auth_headers: AuthHeaders
) -> None:
    world.upload()
    drive(world)
    version = world.order().version
    headers = auth_headers("approver")  # 別の会社の approver
    r = api_client.post(
        f"/orders/{world.order_id}/approve",
        json={"version": version, "line_edits": []},
        headers=headers,
    )
    assert r.status_code == 404
    for path, body in (
        ("reject", {"version": version, "reason": "x"}),
        ("retry", None),
    ):
        r = api_client.post(f"/orders/{world.order_id}/{path}", json=body, headers=headers)
        assert r.status_code == 404, path
    assert world.order().status == "awaiting_approval"
    assert world.order().version == version


# ---- 修正し直し（fix round 1） ----


def test_retry_after_stale_queued_failure_uses_a_fresh_task_name(
    world: World, operator_engine: Engine
) -> None:
    """受け取られないまま捨てられた task（stale queued）で failed になった注文の再実行は、
    使い済みでない新しいタスク名で登録し、見回りを待たずにすぐ受け取られる。"""
    world.upload()
    world.drop_pending()  # intake-1 は一度も受け取られずに捨てられた
    for _ in range(MAX_STAGE_ATTEMPTS):
        world.clock.advance(STALE_QUEUED_SECONDS + 1)
        world.sweep()  # 新しい番号で登録し直すが、それも捨てられる
        world.drop_pending()
    assert world.order().status == "failed"
    used = set(task_names(operator_engine, world.order_id))
    duplicates = len(world.queue.duplicates)

    r = world.post(f"/orders/{world.order_id}/retry")

    assert r.status_code == 200, r.text
    new = task_names(operator_engine, world.order_id)[-1]
    assert new not in used
    assert len(world.queue.duplicates) == duplicates  # 登録が黙って捨てられていない
    attempt = int(new.rsplit("-", 1)[1])
    assert floors(operator_engine, world.order_id)["intake"] == attempt - 1
    # 見回りなしで、次の配信がすぐ受け取る
    assert world.has_pending()
    world.clock.advance(1)
    assert world.deliver_next() == "committed"
    drive(world)
    assert world.order().status == "awaiting_approval"


def test_concurrent_approve_one_wins_other_gets_version_conflict(
    world: World, operator_engine: Engine
) -> None:
    """同じ版番号で2人が同時に承認しても、通るのは1人だけ。もう1人は 409 version_conflict。"""
    stop_at(world, Stage.matching)
    world.upload()
    drive(world)
    version = world.order().version
    tasks_before = len(task_names(operator_engine, world.order_id))
    engine = world.deps.engine
    assert engine is not None
    principal = Principal(uid=world.uid, tenant_id=world.tenant_id, role="approver")
    request = ApproveRequest(version=version, line_edits=[])
    results: list[object] = []

    def approve_in_own_session() -> None:
        try:
            with tenant_session(engine, world.tenant_id) as s:
                results.append(
                    order_actions.approve(s, principal, world.order_id, request, world.clock.now())
                )
        except order_actions.Conflict as e:
            results.append((e.code, e.current_version))

    # 注文の行を先にロックしておき、2つの承認がどちらもロック待ちになってから放す
    with operator_engine.begin() as holder:
        holder.execute(
            text("SELECT id FROM orders WHERE id = :o FOR UPDATE"), {"o": world.order_id}
        )
        threads = [threading.Thread(target=approve_in_own_session) for _ in range(2)]
        for t in threads:
            t.start()
        _wait_for_lock_waiters(operator_engine, 2)
    for t in threads:
        t.join(timeout=10)
    assert sorted(results, key=str) == sorted(
        ["resumed", ("version_conflict", version + 1)], key=str
    )
    assert len(task_names(operator_engine, world.order_id)) == tasks_before + 1
    assert len(reviews(operator_engine, world.order_id)) == 1


def _wait_for_lock_waiters(operator_engine: Engine, n: int) -> None:
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        with operator_engine.connect() as c:
            # テストは1つずつ動くので、ロック待ちの接続はこの2つの承認だけ
            waiting = c.execute(
                text("SELECT count(DISTINCT pid) FROM pg_locks WHERE NOT granted")
            ).scalar_one()
        if waiting >= n:
            return
        time.sleep(0.01)
    raise AssertionError(f"{n} lock waiters did not appear")


def test_approve_needs_review_at_reply_goes_to_awaiting_approval(
    world: World, operator_engine: Engine
) -> None:
    stop_at(world, Stage.reply)
    world.upload()
    drive(world)
    assert (world.order().stage, world.order().status) == ("reply", "needs_review")
    tasks = task_names(operator_engine, world.order_id)

    r = approve(world)

    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "resumed"
    o = world.order()
    assert (o.stage, o.status, o.review_reasons) == ("done", "awaiting_approval", [])
    assert task_names(operator_engine, o.id) == tasks
    assert world.summaries.summaries[(world.tenant_id, o.id)].status == "awaiting_approval"


def test_approve_with_null_reply_date_clears_it(world: World, operator_engine: Engine) -> None:
    world.upload()
    drive(world)
    add_lines(operator_engine, world)
    with operator_engine.begin() as c:
        c.execute(
            text("UPDATE order_lines SET reply_date = '2026-12-24' WHERE order_id = :o"),
            {"o": world.order_id},
        )

    r = approve(world, lines=[{"line_no": 1, "reply_date": None}])

    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "recomputing"  # 回答の下書きを直した回答納期で作り直す
    lines = {ln["line_no"]: ln for ln in r.json()["order"]["lines"]}
    assert (lines[1]["reply_date"], lines[2]["reply_date"]) == (None, "2026-12-24")
    [review] = reviews(operator_engine, world.order_id)
    assert review.changes["lines"] == [
        {"line_no": 1, "reply_date": {"before": "2026-12-24", "after": None}}
    ]


@pytest.mark.parametrize(
    ("lines", "header"),
    [
        ([{"line_no": 1, "quantity": None}], None),
        ([{"line_no": 1, "product_id": None}], None),
        ([{"line_no": 1, "unit": None}], None),
        ([{"line_no": 1, "raw_name": None}], None),
        ([], {"customer_id": None}),
        ([], {"requested_date": None}),
        ([], {"order_number": None}),
    ],
)
def test_approve_with_explicit_null_is_422(
    world: World, operator_engine: Engine, lines: list[dict[str, Any]], header: Any
) -> None:
    world.upload()
    drive(world)
    add_lines(operator_engine, world)
    version = world.order().version
    r = approve(world, lines=lines, header=header)
    assert r.status_code == 422, r.text
    assert world.order().version == version


# ---- ページ画像の署名に失敗しても、確定した操作を 500 にしない（final review C1） ----


def _signing_fails(world: World, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(path: str, ttl_seconds: int) -> str:
        raise AttributeError("you need a private key to sign credentials")

    monkeypatch.setattr(world.deps.blobs, "signed_url", boom)


def test_signing_failure_after_committed_approve_returns_200_without_pages(
    world: World, operator_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    order_id = insert_awaiting(operator_engine, world.tenant_id)
    _signing_fails(world, monkeypatch)

    r = world.post(
        f"/orders/{order_id}/approve", {"version": 1, "line_edits": [], "header_edit": None}
    )

    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "confirmed"
    assert r.json()["order"]["status"] == "confirmed"
    assert r.json()["order"]["pages"] == []


def test_signing_failure_after_reject_and_on_get_returns_200_without_pages(
    world: World, operator_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    order_id = insert_awaiting(operator_engine, world.tenant_id)
    _signing_fails(world, monkeypatch)

    r = world.post(f"/orders/{order_id}/reject", {"version": 1, "reason": "取引先に確認します"})
    assert r.status_code == 200, r.text
    assert (r.json()["status"], r.json()["pages"]) == ("rejected", [])

    got = world.get(f"/orders/{order_id}")
    assert got.status_code == 200, got.text
    assert got.json()["pages"] == []


# ---- 期限切れの登録し直しが残した task の名前を、後の書き込みで使い直さない（final review） ----


def test_recompute_reaching_a_stage_through_commit_uses_a_fresh_task_name(
    world: World, operator_engine: Engine
) -> None:
    """在庫係の試行1が遅れて期限が切れ、見回りが allocation-2 を登録した後に試行1が書き込むと、
    allocation-2 は受け取られないまま（AlreadyDone）残る。後で取引先を直して照合係から
    やり直したとき、照合係の書き込みが allocation-2 の名前を使い直すと、Cloud Tasks がその
    登録を黙って捨てる。新しい名前で登録し、見回りなしで最後まで進むこと。"""
    world.upload()
    while (world.order().stage, world.order().status) != ("allocation", "queued"):
        world.clock.advance(1)
        world.deliver_next()
    # 在庫係の試行1: 受け取った直後に止まる（実際は遅いだけで、後で書き込む）
    with pytest.raises(SimulatedCrash):
        world.deliver_next(crash_at="after_claim")
    world.clock.advance(LEASE_SECONDS[Stage.allocation] + 1)
    world.sweep()  # allocation-2 を登録する（まだ受け取られない）
    assert task_names(operator_engine, world.order_id)[-1] == f"{world.order_id}-allocation-2"
    ctx = StageContext(world.tenant_id, world.order_id, Stage.allocation, 1)
    engine = world.deps.engine
    assert engine is not None
    assert commit_result(engine, ctx, passthrough(ctx), world.clock.now()) == "committed"
    world.sweep()  # 書き込みの outbox（reply-1）を送る
    drive(world)  # allocation-2 は already_done、reply は確定
    assert world.order().status == "awaiting_approval"
    used = set(task_names(operator_engine, world.order_id))
    duplicates = len(world.queue.duplicates)

    r = approve(world, header={"customer_id": str(_customer(operator_engine, world.tenant_id))})
    assert r.json()["outcome"] == "recomputing"
    drive(world)  # 見回りなし

    new = [n for n in task_names(operator_engine, world.order_id) if n not in used]
    allocation = [n for n in new if "-allocation-" in n]
    assert allocation == [f"{world.order_id}-allocation-3"]
    assert len(world.queue.duplicates) == duplicates  # 登録が黙って捨てられていない
    o = world.order()
    assert (o.stage, o.status) == ("done", "awaiting_approval")
    # 数え直しの起点からの1回目として受け取られた（上限の数え方が崩れていない）
    assert floors(operator_engine, o.id)["allocation"] == 2
    with operator_engine.connect() as c:
        attempts = (
            c.execute(
                text(
                    "SELECT attempt FROM stage_runs WHERE order_id = :o AND stage = 'allocation'"
                    " AND outcome = 'committed' ORDER BY attempt"
                ),
                {"o": o.id},
            )
            .scalars()
            .all()
        )
    assert list(attempts) == [1, 3]
