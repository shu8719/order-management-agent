from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from sqlalchemy import Engine, text

from juhacchu.auth.principal import Role
from juhacchu.testing.fakes import FakeTokenVerifier

MakeTenant = Callable[[str], UUID]
MakeUser = Callable[..., str]


class Env:
    def __init__(
        self, engine: Engine, client: httpx.Client, headers: dict[str, str], tenant: UUID
    ) -> None:
        self.engine, self.client, self.headers, self.tenant = engine, client, headers, tenant
        self._no = 0

    def customer(self, name: str) -> UUID:
        with self.engine.begin() as c:
            return c.execute(
                text(
                    "INSERT INTO customers (tenant_id, code, name) VALUES (:t, :c, :n) RETURNING id"
                ),
                {"t": self.tenant, "c": uuid4().hex[:8], "n": name},
            ).scalar_one()

    def order(
        self,
        *,
        status: str = "queued",
        stage: str = "intake",
        received_at: str = "2026-12-01T00:00:00+09:00",
        customer_id: UUID | None = None,
        order_number: str | None = None,
        receipt_no: int | None = None,
        page_count: int = 1,
        storage_path: str = "t/doc/original.pdf",
    ) -> UUID:
        self._no += 1
        no = receipt_no or self._no
        with self.engine.begin() as c:
            doc = c.execute(
                text(
                    "INSERT INTO documents (tenant_id, source, storage_path, content_type,"
                    " page_count, sha256, received_at)"
                    " VALUES (:t, 'upload', :p, 'application/pdf', :pc, :sha, :r) RETURNING id"
                ),
                {
                    "t": self.tenant,
                    "p": storage_path,
                    "pc": page_count,
                    "sha": uuid4().hex,
                    "r": datetime.fromisoformat(received_at),
                },
            ).scalar_one()
            return c.execute(
                text(
                    "INSERT INTO orders (tenant_id, receipt_no, document_id, stage, status,"
                    " customer_id, order_number)"
                    " VALUES (:t, :r, :d, :s, :st, :c, :on) RETURNING id"
                ),
                {
                    "t": self.tenant,
                    "r": no,
                    "d": doc,
                    "s": stage,
                    "st": status,
                    "c": customer_id,
                    "on": order_number,
                },
            ).scalar_one()

    def get(self, path: str, **params: Any) -> httpx.Response:
        return self.client.get(path, params=params, headers=self.headers)


@pytest.fixture
def env(
    api_client: httpx.Client,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> Env:
    tenant = make_tenant("orders-read")
    role: Role = "viewer"
    headers = {"Authorization": f"Bearer {verifier.issue(make_user(tenant, role), tenant, role)}"}
    return Env(operator_engine, api_client, headers, tenant)


def _ids(r: httpx.Response) -> list[str]:
    assert r.status_code == 200, r.text
    return [i["id"] for i in r.json()["items"]]


def test_list_filters_by_comma_statuses(env: Env) -> None:
    a = env.order(status="needs_review")
    b = env.order(status="awaiting_approval")
    env.order(status="confirmed")
    r = env.get("/orders", status="needs_review,awaiting_approval")
    assert sorted(_ids(r)) == sorted([str(a), str(b)])
    assert r.json()["total"] == 2
    assert r.json()["page_size"] == 20


def test_list_counts_ignore_status_filter(env: Env) -> None:
    env.order(status="queued")
    env.order(status="processing")
    env.order(status="needs_review")
    env.order(status="awaiting_approval")
    env.order(status="confirmed")
    env.order(status="rejected")
    env.order(status="failed")
    env.order(status="failed", customer_id=env.customer("別会社"), order_number="X")
    r = env.get("/orders", status="failed")
    body = r.json()
    assert body["total"] == 2
    assert body["counts"] == {
        "all": 8,
        "processing": 2,
        "review": 2,
        "confirmed": 1,
        "rejected": 1,
        "failed": 2,
    }
    # q は counts にも効く
    r = env.get("/orders", status="failed", q="別会社")
    assert r.json()["counts"]["all"] == 1
    assert r.json()["counts"]["failed"] == 1
    assert r.json()["counts"]["confirmed"] == 0


def test_list_date_range_is_jst_inclusive(env: Env) -> None:
    before = env.order(received_at="2026-11-30T23:59:59+09:00")
    first = env.order(received_at="2026-12-01T00:00:00+09:00")
    last = env.order(received_at="2026-12-02T23:59:59+09:00")
    after = env.order(received_at="2026-12-03T00:00:00+09:00")
    r = env.get("/orders", date_from="2026-12-01", date_to="2026-12-02")
    ids = _ids(r)
    assert set(ids) == {str(first), str(last)}
    assert str(before) not in ids and str(after) not in ids
    assert env.get("/orders", date_from="2026-12-03").json()["total"] == 1
    assert env.get("/orders", date_to="2026-11-30").json()["total"] == 1


def test_list_q_matches_receipt_no_customer_or_order_number(env: Env) -> None:
    c = env.customer("山田商事")
    by_no = env.order(receipt_no=1234)
    by_cust = env.order(customer_id=c, receipt_no=1)
    by_num = env.order(order_number="PO-山田-77", receipt_no=2)
    env.order(receipt_no=3)
    assert _ids(env.get("/orders", q="1234")) == [str(by_no)]
    # 数字だけは受注番号の一致（部分一致ではない）
    assert env.get("/orders", q="123").json()["total"] == 0
    assert set(_ids(env.get("/orders", q="山田"))) == {str(by_cust), str(by_num)}
    assert _ids(env.get("/orders", q="po-")) == [str(by_num)]
    # LIKE の特殊文字は文字として扱う
    assert env.get("/orders", q="%").json()["total"] == 0
    assert env.get("/orders", q="99999999999999999999").json()["total"] == 0


def _line(env: Env, order_id: UUID, raw_name: str, product_name: str | None = None) -> None:
    """明細を1行足す。product_name があれば、その名前の品番を作って照合済みにする。"""
    with env.engine.begin() as c:
        product = None
        if product_name is not None:
            product = c.execute(
                text(
                    "INSERT INTO products (tenant_id, code, name, unit, kind)"
                    " VALUES (:t, :c, :n, '個', 'stock') RETURNING id"
                ),
                {"t": env.tenant, "c": uuid4().hex[:8], "n": product_name},
            ).scalar_one()
        c.execute(
            text(
                "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name, product_id)"
                " VALUES (:t, :o, (SELECT coalesce(max(line_no), 0) + 1 FROM order_lines"
                " WHERE order_id = :o), :n, :p)"
            ),
            {"t": env.tenant, "o": order_id, "n": raw_name, "p": product},
        )


def test_list_q_digits_match_receipt_no_exactly_or_order_number_partly(env: Env) -> None:
    by_no = env.order(receipt_no=1234)
    by_num = env.order(order_number="4501234", receipt_no=7)
    po77 = env.order(order_number="PO-77", receipt_no=8)
    env.order(receipt_no=17)
    assert set(_ids(env.get("/orders", q="1234"))) == {str(by_no), str(by_num)}
    # 受付番号は完全一致のまま（17 は当たらない）。注文番号は部分一致（PO-77）
    assert set(_ids(env.get("/orders", q="7"))) == {str(by_num), str(po77)}
    assert _ids(env.get("/orders", q="45012")) == [str(by_num)]


def test_list_q_matches_line_raw_name_or_matched_product_name(env: Env) -> None:
    by_raw = env.order(receipt_no=1)
    _line(env, by_raw, "六角ボルト M8x30")
    by_product = env.order(receipt_no=2)
    _line(env, by_product, "ナット", product_name="フランジナット 特注")
    _line(env, by_product, "ワッシャー")
    env.order(receipt_no=3)
    assert _ids(env.get("/orders", q="ボルト")) == [str(by_raw)]
    assert _ids(env.get("/orders", q="フランジ")) == [str(by_product)]
    # 2行とも当たっても、注文は1件
    assert _ids(env.get("/orders", q="ナット")) == [str(by_product)]
    assert env.get("/orders", q="ナット").json()["counts"]["all"] == 1


def test_list_q_does_not_leak_other_tenant_lines_or_numbers(
    env: Env, make_tenant: MakeTenant, operator_engine: Engine
) -> None:
    mine = env.order(receipt_no=1)
    other = Env(operator_engine, env.client, {}, make_tenant("other-search"))
    theirs = other.order(order_number="98765", receipt_no=98765)
    _line(other, theirs, "他社のボルト", product_name="他社のナット")
    other.customer("他社商事")
    assert env.get("/orders", q="ボルト").json()["total"] == 0
    assert env.get("/orders", q="他社のナット").json()["total"] == 0
    assert env.get("/orders", q="98765").json()["total"] == 0
    assert env.get("/orders", q="876").json()["total"] == 0
    assert _ids(env.get("/orders")) == [str(mine)]


def test_list_rejects_dates_out_of_range(env: Env) -> None:
    env.order()
    for params in (
        {"date_to": "9999-12-31"},
        {"date_from": "0001-01-01"},
        {"date_from": "2101-01-01"},
        {"date_to": "1999-12-31"},
    ):
        r = env.get("/orders", **params)
        assert r.status_code == 422, (params, r.text)
    assert env.get("/orders", date_from="2000-01-01", date_to="2100-12-31").json()["total"] == 1


def test_list_paginates_20_newest_first(env: Env) -> None:
    for i in range(25):
        env.order(received_at=f"2026-12-01T{i // 5:02d}:{(i % 5) * 10:02d}:00+09:00")
    # 受信が同じなら受注番号の大きい順
    tie_low = env.order(received_at="2026-12-02T00:00:00+09:00", receipt_no=1000)
    tie_high = env.order(received_at="2026-12-02T00:00:00+09:00", receipt_no=1001)
    p1 = env.get("/orders").json()
    p2 = env.get("/orders", page=2).json()
    assert p1["total"] == 27 and p1["page"] == 1
    assert len(p1["items"]) == 20 and len(p2["items"]) == 7 and p2["page"] == 2
    assert [i["id"] for i in p1["items"][:2]] == [str(tie_high), str(tie_low)]
    received = [i["received_at"] for i in p1["items"] + p2["items"]]
    assert received == sorted(received, reverse=True)
    assert env.get("/orders", page=9).json()["items"] == []


def test_list_item_matches_summary_shape(env: Env) -> None:
    c = env.customer("山田商事")
    o = env.order(status="awaiting_approval", stage="done", customer_id=c)
    with env.engine.begin() as e:
        e.execute(
            text(
                "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name, quantity,"
                " unit_price) VALUES (:t, :o, 1, 'a', 2000000000, 2000000000),"
                " (:t, :o, 2, 'b', NULL, 5)"
            ),
            {"t": env.tenant, "o": o},
        )
    item = env.get("/orders").json()["items"][0]
    assert item["customer_name"] == "山田商事"
    assert item["line_count"] == 2
    assert item["amount"] == 4_000_000_000_000_000_000
    assert item["version"] == 1
    assert item["batch_approvable"] is True


def test_list_rejects_unknown_status(env: Env) -> None:
    assert env.get("/orders", status="queued,nope").status_code == 422
    assert env.get("/orders", date_from="not-a-date").status_code == 422


def test_detail_has_lines_pages_history_and_version(env: Env) -> None:
    c = env.customer("山田商事")
    o = env.order(
        status="needs_review",
        stage="matching",
        customer_id=c,
        order_number="PO-1",
        page_count=2,
        storage_path="tenant/doc1/original.pdf",
        received_at="2026-12-01T10:00:00+09:00",
    )
    with env.engine.begin() as e:
        p = e.execute(
            text(
                "INSERT INTO products (tenant_id, code, name, unit, kind)"
                " VALUES (:t, 'P-1', '部品A', '個', 'stock') RETURNING id"
            ),
            {"t": env.tenant},
        ).scalar_one()
        e.execute(
            text(
                "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name, quantity,"
                " unit, product_id, confidence, match_candidates) VALUES"
                " (:t, :o, 2, 'second', 1, '個', NULL, '{}', '[]'),"
                " (:t, :o, 1, 'first', 5, '個', :p, CAST(:conf AS jsonb), CAST(:cand AS jsonb))"
            ),
            {
                "t": env.tenant,
                "o": o,
                "p": p,
                "conf": '{"name": 0.9}',
                "cand": f'[{{"product_id": "{p}", "code": "P-1", "name": "部品A", "score": 0.8}}]',
            },
        )
        for n, (stage, attempt, outcome) in enumerate(
            (
                ("intake", 1, "committed"),
                ("extraction", 1, "discarded"),
                ("extraction", 2, "committed"),
                ("matching", 1, "failed"),
                ("matching", 2, None),
            )
        ):
            e.execute(
                text(
                    "INSERT INTO stage_runs (tenant_id, order_id, stage, attempt, outcome,"
                    " started_at) VALUES (:t, :o, :s, :a, :oc, now() + :n * interval '1 second')"
                ),
                {"t": env.tenant, "o": o, "s": stage, "a": attempt, "oc": outcome, "n": n},
            )
        e.execute(
            text("INSERT INTO reply_drafts (tenant_id, order_id, body) VALUES (:t, :o, 'ご回答')"),
            {"t": env.tenant, "o": o},
        )
        e.execute(
            text("UPDATE orders SET header_confidence = '{\"customer\": 0.7}' WHERE id = :o"),
            {"o": o},
        )
    r = env.get(f"/orders/{o}")
    assert r.status_code == 200, r.text
    d = r.json()
    assert d["version"] == 1 and d["status"] == "needs_review"
    assert d["customer"] == {"id": str(c), "name": "山田商事"}
    assert d["source"] == "upload" and d["received_at"].startswith("2026-12-01T01:00:00")
    assert d["header_confidence"] == {"customer": 0.7}
    assert d["failure_reason"] is None
    assert [ln["line_no"] for ln in d["lines"]] == [1, 2]
    first = d["lines"][0]
    assert first["product_code"] == "P-1" and first["product_name"] == "部品A"
    assert [ln["product_locked"] for ln in d["lines"]] == [False, False]  # 人が選んだ品番か
    assert first["confidence"] == {"name": 0.9}
    assert first["candidates"][0]["score"] == 0.8
    assert [p["page_no"] for p in d["pages"]] == [1, 2]
    assert d["pages"][0]["url"] == "memory://tenant/doc1/pages/1.png?ttl=900"
    assert d["reply_draft"] == "ご回答"
    assert [(h["stage"], h["attempt"], h["status"]) for h in d["stage_history"]] == [
        ("intake", 1, "succeeded"),
        ("extraction", 2, "succeeded"),
        ("matching", 1, "failed"),
        ("matching", 2, "processing"),
    ]


def test_detail_failure_reason_is_japanese_not_exception_text(env: Env) -> None:
    o = env.order(status="failed", stage="extraction")
    with env.engine.begin() as e:
        for attempt in (1, 2, 3):
            e.execute(
                text(
                    "INSERT INTO stage_runs (tenant_id, order_id, stage, attempt, outcome, error)"
                    " VALUES (:t, :o, 'extraction', :a, 'failed', 'Traceback: boom')"
                ),
                {"t": env.tenant, "o": o, "a": attempt},
            )
        e.execute(
            text("UPDATE orders SET attempt_floors = '{\"extraction\": 1}' WHERE id = :o"),
            {"o": o},
        )
    d = env.get(f"/orders/{o}").json()
    assert d["failure_reason"] == "読取の処理に2回失敗しました。再実行できます。"
    assert "boom" not in str(d)


def test_other_tenant_order_is_404(
    env: Env,
    verifier: FakeTokenVerifier,
    make_tenant: MakeTenant,
    make_user: MakeUser,
    operator_engine: Engine,
) -> None:
    mine = env.order()
    other_tenant = make_tenant("other")
    other = Env(operator_engine, env.client, {}, other_tenant)
    theirs = other.order()
    assert env.get(f"/orders/{theirs}").status_code == 404
    assert env.get(f"/orders/{uuid4()}").status_code == 404
    assert _ids(env.get("/orders")) == [str(mine)]
    assert env.get("/orders", q=str(1)).json()["total"] == 1


def _product(e: Any, env: Env, code: str, kind: str = "stock", stock: int | None = None) -> UUID:
    pid = e.execute(
        text(
            "INSERT INTO products (tenant_id, code, name, unit, kind)"
            " VALUES (:t, :c, :c, '個', :k) RETURNING id"
        ),
        {"t": env.tenant, "c": code, "k": kind},
    ).scalar_one()
    if stock is not None:
        e.execute(
            text(
                "INSERT INTO inventory (tenant_id, product_id, on_hand, as_of)"
                " VALUES (:t, :p, :n, '2026-11-30T00:00:00+09:00')"
            ),
            {"t": env.tenant, "p": pid, "n": stock},
        )
    return pid


def _cand(*pids_codes: tuple[UUID, str]) -> str:
    import json

    return json.dumps(
        [
            {"product_id": str(p), "code": c, "name": c, "score": 0.9 - i / 10}
            for i, (p, c) in enumerate(pids_codes)
        ]
    )


def _line_row(e: Any, env: Env, o: UUID, no: int, product: UUID | None, cands: str = "[]") -> UUID:
    return e.execute(
        text(
            "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name, quantity,"
            " product_id, match_candidates) VALUES (:t, :o, :n, 'x', 1, :p, CAST(:c AS jsonb))"
            " RETURNING id"
        ),
        {"t": env.tenant, "o": o, "n": no, "p": product, "c": cands},
    ).scalar_one()


def _alloc(e: Any, env: Env, o: UUID, line: UUID, product: UUID, qty: int, cleared: bool) -> None:
    e.execute(
        text(
            "INSERT INTO allocations (tenant_id, order_id, order_line_id, product_id, quantity,"
            " cleared_at) VALUES (:t, :o, :l, :p, :q, CASE WHEN :c THEN now() END)"
        ),
        {"t": env.tenant, "o": o, "l": line, "p": product, "q": qty, "c": cleared},
    )


def test_candidates_have_stock_and_recommendation(env: Env) -> None:
    o = env.order(status="needs_review", stage="matching")
    with env.engine.begin() as e:
        a = _product(e, env, "A", stock=40)
        b = _product(e, env, "B")  # 在庫の行なし
        c = _product(e, env, "C", stock=5)
        _line_row(e, env, o, 1, None, _cand((a, "A"), (b, "B")))
        _line_row(e, env, o, 2, c, _cand((c, "C"), (a, "A")))  # 決まっている明細
    lines = env.get(f"/orders/{o}").json()["lines"]
    first = lines[0]["candidates"]
    assert [(x["on_hand"], x["recommended"]) for x in first] == [(40, True), (None, False)]
    second = lines[1]["candidates"]
    assert [(x["on_hand"], x["recommended"]) for x in second] == [(5, False), (40, False)]


def test_line_stock_excludes_own_allocation(env: Env) -> None:
    o = env.order(status="needs_review", stage="allocation")
    other = env.order()
    with env.engine.begin() as e:
        a = _product(e, env, "A", stock=40)
        mine = _line_row(e, env, o, 1, a)
        theirs = _line_row(e, env, other, 1, a)
        _alloc(e, env, o, mine, a, 10, False)
        _alloc(e, env, other, theirs, a, 7, False)
        _alloc(e, env, other, theirs, a, 99, True)  # 解除済みは数えない
    stock = env.get(f"/orders/{o}").json()["lines"][0]["stock"]
    assert stock["on_hand"] == 40
    assert stock["provisional_others"] == 7
    assert stock["as_of"].startswith("2026-11-29T15:00:00")


def test_incoming_only_future_and_sorted(env: Env) -> None:
    o = env.order(status="needs_review", stage="allocation")
    with env.engine.begin() as e:
        a = _product(e, env, "A", stock=1)
        other = _product(e, env, "Z", stock=1)
        _line_row(e, env, o, 1, a)
        for pid, day, qty in (
            (a, "2026-12-05", 7),
            (a, "2026-11-30", 99),  # 過去
            (a, "2026-12-01", 3),  # 今日（日本時間）は含む
            (other, "2026-12-02", 1),
        ):
            e.execute(
                text(
                    "INSERT INTO inbound_schedules (tenant_id, product_id, date, quantity)"
                    " VALUES (:t, :p, :d, :q)"
                ),
                {"t": env.tenant, "p": pid, "d": day, "q": qty},
            )
    stock = env.get(f"/orders/{o}").json()["lines"][0]["stock"]
    assert stock["incoming"] == [
        {"date": "2026-12-01", "quantity": 3},
        {"date": "2026-12-05", "quantity": 7},
    ]


def test_make_to_order_line_has_no_stock(env: Env) -> None:
    o = env.order(status="needs_review", stage="allocation")
    with env.engine.begin() as e:
        m = _product(e, env, "M", kind="make_to_order", stock=9)
        n = _product(e, env, "N")  # 在庫品だが在庫の行なし
        _line_row(e, env, o, 1, m)
        _line_row(e, env, o, 2, n)
        _line_row(e, env, o, 3, None)
    lines = env.get(f"/orders/{o}").json()["lines"]
    assert [ln["stock"] for ln in lines] == [None, None, None]
