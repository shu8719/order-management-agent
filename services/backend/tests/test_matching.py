"""照合係（matching）: 品番の完全一致 → 正規化 → ベクトル検索で品番を決め、決めきれない・
数量や単価がおかしい明細で止める（設計書7.1・7.3）。"""

import json
import math
from typing import Any
from uuid import UUID, uuid4

import pytest
from conftest import MakeTenant, World
from sqlalchemy import Engine, Row, text

from juhacchu.pipeline.build import build_handlers
from juhacchu.pipeline.handlers import PASSTHROUGH_HANDLERS
from juhacchu.pipeline.matching import (
    MATCH_MARGIN_MIN,
    document_text,
    query_text,
)
from juhacchu.pipeline.stages import Stage
from juhacchu.settings import Settings
from juhacchu.testing.fakes import ScriptedLlm

DIM = 768
EMBED_MODEL = "gemini-embedding-001"
UNDECIDED_1 = "1行目の品番を決めきれませんでした。候補から選んでください。"
EMPTY_MASTER = "品番マスタに品目がありません。品番マスタを登録してください。"


def vec(cos: float, side: float = 1.0, axis: int = 1) -> list[float]:
    """基準のベクトル `vec(1.0)` との cosine 類似度が `cos` になる単位ベクトル。

    `side` を変えると、基準をはさんで反対側になる（同じ類似度でも別の向き）。
    """
    v = [0.0] * DIM
    v[0] = cos
    v[axis] = side * math.sqrt(max(0.0, 1 - cos * cos))
    return v


QUERY = vec(1.0)


class M:
    def __init__(self, world: World, llm: ScriptedLlm, db: Engine) -> None:
        self.world, self.llm, self.db = world, llm, db
        self.customer_id = self.customer("C001")

    # ---- マスタ ----

    def customer(self, code: str) -> UUID:
        with self.db.begin() as c:
            return c.execute(
                text(
                    "INSERT INTO customers (tenant_id, code, name) VALUES (:t, :c, :n) RETURNING id"
                ),
                {"t": self.world.tenant_id, "c": code, "n": f"取引先{code}"},
            ).scalar_one()

    def product(
        self,
        code: str,
        name: str,
        *,
        unit_price: int | None = None,
        vector: list[float] | None = None,
        tenant_id: UUID | None = None,
    ) -> UUID:
        """品番を足す。`vector` があれば、その品番の文の埋め込みとして台本に載せる。"""
        if vector is not None:
            self.llm.add_vectors({document_text(code, name): vector})
        with self.db.begin() as c:
            return c.execute(
                text(
                    "INSERT INTO products (tenant_id, code, name, unit, unit_price, kind)"
                    " VALUES (:t, :c, :n, '個', :p, 'stock') RETURNING id"
                ),
                {"t": tenant_id or self.world.tenant_id, "c": code, "n": name, "p": unit_price},
            ).scalar_one()

    def embedded(self, product_id: UUID) -> Row[Any]:
        with self.db.connect() as c:
            return c.execute(
                text("SELECT embedding, embedded_text FROM products WHERE id = :p"),
                {"p": product_id},
            ).one()

    # ---- 注文 ----

    def reach_matching(self, *lines: tuple[str | None, str, int | None, int | None]) -> None:
        """アップロードし、受付・読取（素通り）を済ませ、明細と取引先を入れて照合の task を待つ。

        明細は (品番, 品名, 数量, 単価)。
        """
        w = self.world
        w.upload()
        assert w.deliver_next() == "committed"  # 受付
        assert w.deliver_next() == "committed"  # 読取
        assert w.order().stage == "matching"
        with self.db.begin() as c:
            c.execute(
                text("UPDATE orders SET customer_id = :c WHERE id = :o"),
                {"c": self.customer_id, "o": w.order_id},
            )
            for n, (code, name, qty, price) in enumerate(lines, start=1):
                c.execute(
                    text(
                        "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_code,"
                        " raw_name, quantity, unit, unit_price)"
                        " VALUES (:t, :o, :n, :c, :name, :q, '個', :p)"
                    ),
                    {
                        "t": w.tenant_id,
                        "o": w.order_id,
                        "n": n,
                        "c": code,
                        "name": name,
                        "q": qty,
                        "p": price,
                    },
                )

    def lines(self) -> list[Row[Any]]:
        with self.db.connect() as c:
            return list(
                c.execute(
                    text("SELECT * FROM order_lines WHERE order_id = :o ORDER BY line_no"),
                    {"o": self.world.order_id},
                ).all()
            )

    def runs(self) -> list[Row[Any]]:
        with self.db.connect() as c:
            return list(
                c.execute(
                    text(
                        "SELECT * FROM stage_runs WHERE order_id = :o AND stage = 'matching'"
                        " ORDER BY attempt"
                    ),
                    {"o": self.world.order_id},
                ).all()
            )

    def document_calls(self) -> list[list[str]]:
        return [c.texts for c in self.llm.embed_calls if c.task == "document"]

    def query_calls(self) -> list[list[str]]:
        return [c.texts for c in self.llm.embed_calls if c.task == "query"]

    def past_order(self, customer_id: UUID, status: str, *lines: tuple[UUID, int]) -> None:
        """過去の注文（状態 `status`）を、明細 (品番, 数量) 付きで直接作る。"""
        t = self.world.tenant_id
        with self.db.begin() as c:
            no = c.execute(
                text(
                    "UPDATE tenants SET next_receipt_no = next_receipt_no + 1"
                    " WHERE id = :t RETURNING next_receipt_no - 1"
                ),
                {"t": t},
            ).scalar_one()
            doc = c.execute(
                text(
                    "INSERT INTO documents"
                    " (tenant_id, source, storage_path, content_type, page_count, sha256)"
                    " VALUES (:t, 'upload', 'x', 'application/pdf', 1, :sha) RETURNING id"
                ),
                {"t": t, "sha": uuid4().hex},
            ).scalar_one()
            stage = "done" if status in ("confirmed", "awaiting_approval") else "matching"
            order = c.execute(
                text(
                    "INSERT INTO orders (tenant_id, receipt_no, document_id, stage, status,"
                    " customer_id) VALUES (:t, :r, :d, :s, :st, :c) RETURNING id"
                ),
                {"t": t, "r": no, "d": doc, "s": stage, "st": status, "c": customer_id},
            ).scalar_one()
            for n, (product_id, qty) in enumerate(lines, start=1):
                c.execute(
                    text(
                        "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name,"
                        " quantity, product_id) VALUES (:t, :o, :n, 'x', :q, :p)"
                    ),
                    {"t": t, "o": order, "n": n, "q": qty, "p": product_id},
                )


@pytest.fixture
def m(world: World, operator_engine: Engine) -> M:
    llm = ScriptedLlm()
    world.deps.llm = llm
    handlers = build_handlers(world.deps, llm)
    world.deps.handlers = {**PASSTHROUGH_HANDLERS, Stage.matching: handlers[Stage.matching]}
    return M(world, llm, operator_engine)


def _candidates(row: Row[Any]) -> list[tuple[str, float]]:
    return [(c["code"], round(c["score"], 3)) for c in row.match_candidates]


# ---- 決まる ----


def test_exact_code_match_decides(m: M) -> None:
    bolt = m.product("P-1001", "六角ボルト M8x30", unit_price=12)
    m.product("P-1002", "ステンレスワッシャー M8", unit_price=5)
    m.reach_matching(("ｐ－１００１", "ボルト（品名は違う）", 100, 12))

    assert m.world.deliver_next() == "committed"

    order = m.world.order()
    assert (order.stage, order.status, order.review_reasons) == ("allocation", "queued", [])
    [line] = m.lines()
    assert line.product_id == bolt
    assert line.match_candidates == [
        {"product_id": str(bolt), "code": "P-1001", "name": "六角ボルト M8x30", "score": 1.0}
    ]
    assert line.product_locked is False
    assert m.llm.embed_calls == []  # 完全一致で決まれば埋め込みは使わない
    [run] = m.runs()
    assert run.output["lines"] == [
        {
            "line_no": 1,
            "method": "code",
            "product_id": str(bolt),
            "candidates": [{"product_id": str(bolt), "code": "P-1001", "score": 1.0}],
        }
    ]


def test_normalized_name_match_decides(m: M) -> None:
    bolt = m.product("P-1001", "六角ボルト M8x30")
    m.product("P-1002", "ステンレスワッシャー M8")
    washer_line = ("X-999", "ｽﾃﾝﾚｽﾜｯｼｬｰ　Ｍ８", 10, None)  # 品番は知らない番号、品名は一致
    m.reach_matching((None, " 六角ボルト　Ｍ８ｘ３０ ", 5, None), washer_line)

    assert m.world.deliver_next() == "committed"

    assert m.world.order().review_reasons == []
    first, second = m.lines()
    assert first.product_id == bolt
    assert [c["code"] for c in second.match_candidates] == ["P-1002"]
    assert [r["method"] for r in m.runs()[0].output["lines"]] == ["name", "name"]
    assert m.llm.embed_calls == []


def test_vector_match_decides_when_clear(m: M) -> None:
    bolt = m.product("P-1001", "六角ボルト M8x30", vector=vec(0.95))
    m.product("P-1002", "ステンレスワッシャー M8", vector=vec(0.60, -1))
    m.llm.add_vectors({query_text("BLT-8", "ボルト８ミリ"): QUERY})
    m.reach_matching(("BLT-8", "ボルト８ミリ", 10, None))

    assert m.world.deliver_next() == "committed"

    order = m.world.order()
    assert (order.stage, order.status) == ("allocation", "queued")
    [line] = m.lines()
    assert line.product_id == bolt
    assert _candidates(line) == [("P-1001", 0.95), ("P-1002", 0.6)]
    assert m.document_calls() == [["P-1001 六角ボルト M8x30", "P-1002 ステンレスワッシャー M8"]]
    assert m.query_calls() == [["BLT-8 ボルト8ミリ"]]
    assert all(c.timeout_seconds == 150 for c in m.llm.embed_calls)
    [run] = m.runs()
    # 埋め込みのモデルとトークン数（呼び出しの合計）を残す
    assert (run.model, run.input_tokens, run.output_tokens) == (EMBED_MODEL, 30, 0)
    assert run.input["model"] == EMBED_MODEL
    assert run.input["match_margin_min"] == MATCH_MARGIN_MIN == 0.05
    assert run.output["lines"][0]["method"] == "vector"


# ---- 決めきれない ----


def test_close_candidates_need_review(m: M) -> None:
    m.product("P-1001", "六角ボルト M8x30", vector=vec(0.80))
    m.product("P-1006", "六角穴付きボルト M6x25", vector=vec(0.78, -1))
    m.product("P-1003", "六角ナット M8", vector=vec(0.50, 1, axis=2))
    m.product("P-2001", "ベアリング 6204ZZ", vector=vec(0.10, -1, axis=2))
    m.llm.add_vectors({query_text(None, "ボルト"): QUERY})
    m.reach_matching((None, "ボルト", 10, None))

    assert m.world.deliver_next() == "committed"

    order = m.world.order()
    assert (order.stage, order.status) == ("matching", "needs_review")
    assert order.review_reasons == [UNDECIDED_1]
    [line] = m.lines()
    assert line.product_id is None
    assert _candidates(line) == [("P-1001", 0.8), ("P-1006", 0.78), ("P-1003", 0.5)]
    assert set(line.match_candidates[0]) == {"product_id", "code", "name", "score"}


def test_low_similarity_needs_review(m: M) -> None:
    m.product("P-1001", "六角ボルト M8x30", vector=vec(0.45))
    m.llm.add_vectors({query_text(None, "なにか"): QUERY})
    m.reach_matching((None, "なにか", 10, None))

    m.world.deliver_next()

    assert m.world.order().review_reasons == [UNDECIDED_1]
    [line] = m.lines()
    assert (line.product_id, _candidates(line)) == (None, [("P-1001", 0.45)])


def test_similarity_threshold_comes_from_tenant_settings(m: M) -> None:
    with m.db.begin() as c:
        c.execute(
            text(
                "UPDATE tenants SET settings = jsonb_build_object('review_criteria',"
                " jsonb_build_object('match_similarity_min', 0.4)) WHERE id = :t"
            ),
            {"t": m.world.tenant_id},
        )
    bolt = m.product("P-1001", "六角ボルト M8x30", vector=vec(0.45))
    m.llm.add_vectors({query_text(None, "なにか"): QUERY})
    m.reach_matching((None, "なにか", 10, None))

    m.world.deliver_next()

    assert m.world.order().review_reasons == []
    assert m.lines()[0].product_id == bolt


def test_matching_with_empty_master_needs_review(m: M) -> None:
    m.reach_matching(("P-1001", "六角ボルト", 10, None), (None, "ナット", 5, None))

    assert m.world.deliver_next() == "committed"

    order = m.world.order()
    assert (order.stage, order.status) == ("matching", "needs_review")
    assert order.review_reasons == [EMPTY_MASTER]  # 1つだけ
    assert [ln.match_candidates for ln in m.lines()] == [[], []]
    assert m.llm.embed_calls == []


# ---- 人が選んだ品番 ----


def test_matching_keeps_human_chosen_product(m: M, operator_engine: Engine) -> None:
    """人が品番を選んだあと、取引先を直して照合からやり直しても、選んだ品番は上書きされない。"""
    w = m.world
    m.product("P-1001", "六角ボルト M8x30", unit_price=12, vector=vec(0.80))
    chosen = m.product("P-1006", "六角穴付きボルト M6x25", unit_price=15, vector=vec(0.78, -1))
    m.llm.add_vectors({query_text(None, "ボルト"): QUERY})
    m.reach_matching((None, "ボルト", 10, 15))
    w.deliver_next()
    assert w.order().review_reasons == [UNDECIDED_1]
    candidates_before = m.lines()[0].match_candidates
    other_customer = m.customer("C002")

    r = w.post(
        f"/orders/{w.order_id}/approve",
        {
            "version": w.order().version,
            "line_edits": [{"line_no": 1, "product_id": str(chosen)}],
            "header_edit": {"customer_id": str(other_customer)},
        },
    )
    assert r.status_code == 200, r.text
    [line] = m.lines()
    assert (line.product_id, line.product_locked) == (chosen, True)
    assert w.order().stage == "matching"
    calls_before = len(m.llm.embed_calls)

    w.clock.advance(1)
    assert w.deliver_next() == "committed"

    order = w.order()
    assert (order.stage, order.status, order.review_reasons) == ("allocation", "queued", [])
    [line] = m.lines()
    assert (line.product_id, line.product_locked) == (chosen, True)
    assert line.match_candidates == candidates_before
    assert len(m.llm.embed_calls) == calls_before  # 決まった行は探し直さない
    assert m.runs()[-1].output["lines"] == [
        {"line_no": 1, "method": "locked", "product_id": str(chosen), "candidates": []}
    ]


# ---- 異常 ----


def test_quantity_far_above_average_needs_review(m: M) -> None:
    bolt = m.product("P-1001", "六角ボルト M8x30")
    nut = m.product("P-1003", "六角ナット M8")
    washer = m.product("P-1002", "ステンレスワッシャー M8")
    m.past_order(m.customer_id, "confirmed", (bolt, 10), (nut, 4))
    m.past_order(m.customer_id, "confirmed", (bolt, 15))
    m.past_order(m.customer_id, "awaiting_approval", (bolt, 1))  # 確定していない注文は数えない
    m.past_order(m.customer("C009"), "confirmed", (bolt, 1000))  # 別の取引先は数えない
    m.reach_matching(
        ("P-1001", "六角ボルト", 63, None),  # 平均 12.5 の 5 倍 = 62.5 以上
        ("P-1003", "六角ナット", 19, None),  # 平均 4 の 5 倍 = 20 未満
        ("P-1002", "ワッシャー", 9999, None),  # 過去が無ければ比べない
    )

    m.world.deliver_next()

    order = m.world.order()
    assert (order.stage, order.status) == ("matching", "needs_review")
    assert order.review_reasons == [
        "1行目の数量が、この取引先のいつもの量（平均 12.5）より"
        "大きく外れています。確かめてください。"
    ]
    assert [ln.product_id for ln in m.lines()] == [bolt, nut, washer]


def test_quantity_ratio_comes_from_tenant_settings(m: M) -> None:
    with m.db.begin() as c:
        c.execute(
            text(
                "UPDATE tenants SET settings = jsonb_build_object('review_criteria',"
                " jsonb_build_object('quantity_ratio_max', 2)) WHERE id = :t"
            ),
            {"t": m.world.tenant_id},
        )
    bolt = m.product("P-1001", "六角ボルト M8x30")
    m.past_order(m.customer_id, "confirmed", (bolt, 10))
    m.reach_matching(("P-1001", "六角ボルト", 20, None))

    m.world.deliver_next()

    assert m.world.order().review_reasons == [
        "1行目の数量が、この取引先のいつもの量（平均 10）より大きく外れています。確かめてください。"
    ]


def test_unit_price_differs_from_master_needs_review(m: M) -> None:
    m.product("P-3001", "アルミ固定ブラケット A型", unit_price=1250)
    m.product("P-1001", "六角ボルト M8x30", unit_price=12)
    m.product("P-1002", "ステンレスワッシャー M8")  # マスタに単価なし
    m.reach_matching(
        ("P-3001", "ブラケット", 2, 1300),
        ("P-1001", "ボルト", 10, None),  # 注文書に単価なし
        ("P-1002", "ワッシャー", 10, 5),
        ("P-1001", "ボルト", 10, 12),  # 同じ
    )

    m.world.deliver_next()

    order = m.world.order()
    assert (order.stage, order.status) == ("matching", "needs_review")
    assert order.review_reasons == [
        "1行目の単価が品番マスタ（1,250円）と違います。確かめてください。"
    ]


# ---- 埋め込み ----


def test_missing_embeddings_are_created_once(m: M) -> None:
    """品番の埋め込みは、段階が失敗して2回配信されても1回分しか作らない（保存は先に確定する）。"""
    w = m.world
    bolt = m.product("P-1001", "六角ボルト M8x30", vector=vec(0.95))
    m.product("P-1002", "ステンレスワッシャー M8", vector=vec(0.2, -1))
    m.llm.add_vectors({query_text(None, "ボルト"): QUERY})
    m.llm.add_embed_failure("query", RuntimeError("embedding API unavailable"))
    m.reach_matching((None, "ボルト", 10, None))

    assert w.deliver_next() == "retry"
    w.clock.advance(1)
    assert w.deliver_next() == "committed"

    assert m.document_calls() == [["P-1001 六角ボルト M8x30", "P-1002 ステンレスワッシャー M8"]]
    assert len(m.query_calls()) == 2
    stored = m.embedded(bolt)
    assert stored.embedded_text == "P-1001 六角ボルト M8x30"
    saved = json.loads(stored.embedding)  # 生の SQL では vector は文字列で返る
    assert [round(x, 6) for x in saved[:2]] == [0.95, round(math.sqrt(1 - 0.95**2), 6)]
    assert m.lines()[0].product_id == bolt


def test_stale_embedding_is_recreated(m: M) -> None:
    """名前が変わった（`embedded_text` が今の「code name」と違う）品番は埋め込み直す。"""
    bolt = m.product("P-1001", "六角ボルト M8x30", vector=vec(0.95))
    m.product("P-1002", "ステンレスワッシャー M8", vector=vec(0.2, -1))
    with m.db.begin() as c:
        c.execute(
            text(
                "UPDATE products SET embedding = CAST(:e AS vector), embedded_text = :t"
                " WHERE tenant_id = :tenant"
            ),
            {"e": json.dumps(vec(0.1)), "t": "old text", "tenant": m.world.tenant_id},
        )
        c.execute(
            text(
                "UPDATE products SET embedded_text = 'P-1002 ステンレスワッシャー M8'"
                " WHERE code = 'P-1002' AND tenant_id = :tenant"
            ),
            {"tenant": m.world.tenant_id},
        )
    m.llm.add_vectors({query_text(None, "ボルト"): QUERY})
    m.reach_matching((None, "ボルト", 10, None))

    m.world.deliver_next()

    assert m.document_calls() == [["P-1001 六角ボルト M8x30"]]
    assert m.lines()[0].product_id == bolt


def test_embeds_all_missing_products_in_batches(m: M) -> None:
    """1回の埋め込みに入れる文の数は `Settings.embedding_batch_size`（品番の側も明細の側も）。"""
    assert Settings(environment="prod").embedding_batch_size == 100
    m.world.deps.settings = m.world.deps.settings.model_copy(update={"embedding_batch_size": 4})
    count = 10
    for i in range(count):
        m.product(f"Q-{i:04d}", f"部品{i}", vector=vec(0.1 + 0.8 * i / count, axis=1 + i % 5))
    names = [f"部品{i}の別名" for i in range(5)]
    m.llm.add_vectors({query_text(None, n): QUERY for n in names})
    m.reach_matching(*[(None, n, 10, None) for n in names])

    m.world.deliver_next()

    assert [len(t) for t in m.document_calls()] == [4, 4, 2]
    assert [len(t) for t in m.query_calls()] == [4, 1]
    with m.db.connect() as c:
        missing = c.execute(
            text("SELECT count(*) FROM products WHERE tenant_id = :t AND embedding IS NULL"),
            {"t": m.world.tenant_id},
        ).scalar_one()
    assert missing == 0
    assert len(m.lines()[0].match_candidates) == 3


def test_embedding_failure_retries_then_fails(m: M) -> None:
    w = m.world
    m.product("P-1001", "六角ボルト M8x30", vector=vec(0.95))
    attempts = w.deps.settings.max_task_attempts
    m.llm.add_embed_failure(
        "document", *[RuntimeError("embedding API unavailable") for _ in range(attempts)]
    )
    m.reach_matching((None, "ボルト", 10, None))

    outcomes: list[str] = []
    for _ in range(attempts):
        w.clock.advance(1)
        outcomes.append(w.deliver_next())

    assert outcomes == ["retry"] * (attempts - 1) + ["failed"]
    order = w.order()
    assert (order.stage, order.status) == ("matching", "failed")
    last = m.runs()[-1]
    assert last.outcome == "failed"
    assert "embedding API unavailable" in last.error
    assert m.lines()[0].product_id is None


# ---- 会社の分離 ----


def test_other_tenant_products_never_candidates(m: M, make_tenant: MakeTenant) -> None:
    other = make_tenant("other")
    # 別の会社の品番: 同じ品番・同じ品名・問い合わせと同じ向きの埋め込み
    with m.db.begin() as c:
        c.execute(
            text(
                "INSERT INTO products (tenant_id, code, name, unit, kind, embedding, embedded_text)"
                " VALUES (:t, 'X-1', 'ボルト', '個', 'stock', CAST(:e AS vector), 'X-1 ボルト'),"
                " (:t, 'Y-1', '未埋め込み', '個', 'stock', NULL, NULL)"
            ),
            {"t": other, "e": json.dumps(QUERY)},
        )
    ours = m.product("P-1001", "六角ボルト M8x30", vector=vec(0.9))
    m.llm.add_vectors({query_text("X-1", "ボルト"): QUERY})
    m.reach_matching(("X-1", "ボルト", 10, None))

    m.world.deliver_next()

    [line] = m.lines()
    assert line.product_id == ours
    assert _candidates(line) == [("P-1001", 0.9)]
    assert m.document_calls() == [["P-1001 六角ボルト M8x30"]]  # 別の会社の品番は埋め込まない


# ---- 段4の評価に残す中身（stage_runs.output） ----


def test_output_records_method_decision_and_top3_candidates(m: M) -> None:
    bolt = m.product("P-1001", "六角ボルト M8x30", vector=vec(0.80))
    m.product("P-1006", "六角穴付きボルト M6x25", vector=vec(0.78, -1))
    m.product("P-1003", "六角ナット M8", vector=vec(0.50, 1, axis=2))
    m.product("P-2001", "ベアリング 6204ZZ", vector=vec(0.10, -1, axis=2))
    m.llm.add_vectors({query_text(None, "ボルト"): QUERY})
    m.reach_matching((None, "ボルト", 10, None), ("p-1001", "x", 1, None))

    m.world.deliver_next()

    [run] = m.runs()
    first, second = run.output["lines"]
    assert (first["method"], first["product_id"]) == ("undecided", None)
    assert [(c["code"], round(c["score"], 3)) for c in first["candidates"]] == [
        ("P-1001", 0.8),
        ("P-1006", 0.78),
        ("P-1003", 0.5),
    ]
    assert set(first["candidates"][0]) == {"product_id", "code", "score"}
    assert (second["method"], second["product_id"]) == ("code", str(bolt))
    assert [c["code"] for c in second["candidates"]] == ["P-1001"]


# ---- 品番が変わった明細の仮引当（final review I4） ----


def test_changing_a_lines_product_releases_its_old_allocation(m: M) -> None:
    """照合が明細の品番を変えたら、その明細の古い仮引当を戻し、在庫係の結果を消す。品番が
    変わらない明細の仮引当はそのまま（在庫係が引き当て直す）。"""
    old = m.product("P-9000", "古い品番")
    bolt = m.product("P-1001", "六角ボルト M8x30")
    m.reach_matching(("P-1001", "ボルト", 10, None), ("P-1001", "ボルト", 5, None))
    t, o = m.world.tenant_id, m.world.order_id
    with m.db.begin() as c:
        for line_no, product in ((1, old), (2, bolt)):
            line_id = c.execute(
                text(
                    "UPDATE order_lines SET product_id = :p, allocation_outcome = 'allocated'"
                    " WHERE order_id = :o AND line_no = :n RETURNING id"
                ),
                {"p": product, "o": o, "n": line_no},
            ).scalar_one()
            c.execute(
                text(
                    "INSERT INTO allocations (tenant_id, order_id, order_line_id, product_id,"
                    " quantity) VALUES (:t, :o, :l, :p, 1)"
                ),
                {"t": t, "o": o, "l": line_id, "p": product},
            )

    assert m.world.deliver_next() == "committed"

    first, second = m.lines()
    assert (first.product_id, first.allocation_outcome) == (bolt, None)
    assert (second.product_id, second.allocation_outcome) == (bolt, "allocated")
    with m.db.connect() as c:
        active = c.execute(
            text(
                "SELECT l.line_no FROM allocations a JOIN order_lines l ON l.id = a.order_line_id"
                " WHERE a.order_id = :o AND a.cleared_at IS NULL ORDER BY l.line_no"
            ),
            {"o": o},
        ).scalars()
        assert list(active) == [2]
