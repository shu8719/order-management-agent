"""承認・差し戻し・再実行・まとめて承認（設計書7.2 規則2〜7、9章）。

api（承認など）と worker（段階・見回り）を `World` で同じ fake・時計・DB につなぎ、承認の後に
パイプラインが本当に再開・やり直しをすることまで確かめる。段階の handler は素通り
（止めたい段階だけ確認待ちにする handler に差し替える）。
"""

from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from conftest import AuthHeaders, World
from sqlalchemy import Engine, Row, text

from juhacchu.pipeline.handlers import StageContext, StageResult
from juhacchu.pipeline.runner import MAX_STAGE_ATTEMPTS, claim
from juhacchu.pipeline.stages import LEASE_SECONDS, Stage
from juhacchu.testing.fakes import SimulatedCrash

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
    product = add_product(operator_engine, world.tenant_id)

    r = approve(
        world,
        lines=[
            {"line_no": 1, "raw_name": "六角ボルト", "reply_date": "2026-12-24"},
            # 品番が決まっていなかった行で品番を選ぶのは、計算に関わる修正ではない
            {"line_no": 2, "product_id": str(product)},
        ],
        header={"order_number": "PO-9"},
    )

    assert r.status_code == 200, r.text
    assert r.json()["outcome"] == "confirmed"
    o = world.order()
    assert (o.status, o.human_edited, o.order_number) == ("confirmed", True, "PO-9")
    lines = {ln["line_no"]: ln for ln in r.json()["order"]["lines"]}
    assert (lines[1]["raw_name"], lines[1]["reply_date"]) == ("六角ボルト", "2026-12-24")
    assert lines[2]["product_id"] == str(product)
    [review] = reviews(operator_engine, o.id)
    assert review.action == "approve"
    assert review.changes["header"] == {"order_number": {"before": None, "after": "PO-9"}}
    assert review.changes["lines"] == [
        {
            "line_no": 1,
            "raw_name": {"before": "ボルト", "after": "六角ボルト"},
            "reply_date": {"before": None, "after": "2026-12-24"},
        },
        {"line_no": 2, "product_id": {"before": None, "after": str(product)}},
    ]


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


def test_approve_customer_edit_recomputes_from_matching(
    world: World, operator_engine: Engine
) -> None:
    world.upload()
    drive(world)
    r = approve(world, header={"customer_id": str(_customer(operator_engine, world.tenant_id))})
    assert r.json()["outcome"] == "recomputing"
    assert world.order().stage == "matching"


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
