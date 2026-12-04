"""照合係（matching）: 品番の完全一致 → 正規化 → ベクトル検索で品番を決め、決めきれない・
数量や単価がおかしい明細で止める（設計書7.1・7.3）。"""

import json
import math
from collections.abc import Callable, Sequence
from typing import Any
from uuid import UUID, uuid4

import pytest
from conftest import MakeTenant, World
from sqlalchemy import Engine, Row, text

from juhacchu.llm.port import EmbedResult, EmbedTask
from juhacchu.pipeline.build import build_handlers
from juhacchu.pipeline.handlers import PASSTHROUGH_HANDLERS
from juhacchu.pipeline.matching import (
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
        unit: str = "個",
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
                    " VALUES (:t, :c, :n, :u, :p, 'stock') RETURNING id"
                ),
                {
                    "t": tenant_id or self.world.tenant_id,
                    "c": code,
                    "n": name,
                    "u": unit,
                    "p": unit_price,
                },
            ).scalar_one()

    def criteria(self, **values: float) -> None:
        """会社の設定の確認の基準を変える（書かない項目は既定値）。"""
        with self.db.begin() as c:
            c.execute(
                text("UPDATE tenants SET settings = CAST(:s AS jsonb) WHERE id = :t"),
                {"s": json.dumps({"review_criteria": values}), "t": self.world.tenant_id},
            )

    def during_embed(
        self,
        monkeypatch: pytest.MonkeyPatch,
        task: EmbedTask,
        call: int,
        action: Callable[[], None],
    ) -> None:
        """`task` の埋め込みの `call` 回目の呼び出しの間（応答を返す前）に `action` を起こす。"""
        original = self.llm.embed
        seen = 0

        def embed(
            *,
            model: str,
            texts: Sequence[str],
            task: EmbedTask,
            timeout_seconds: float | None = None,
        ) -> EmbedResult:
            nonlocal seen
            result = original(model=model, texts=texts, task=task, timeout_seconds=timeout_seconds)
            if task == hooked:
                seen += 1
                if seen == call:
                    action()
            return result

        hooked = task
        monkeypatch.setattr(self.llm, "embed", embed)

    def embedded(self, product_id: UUID) -> Row[Any]:
        with self.db.connect() as c:
            return c.execute(
                text("SELECT embedding, embedded_text FROM products WHERE id = :p"),
                {"p": product_id},
            ).one()

    # ---- 注文 ----

    def reach_matching(
        self,
        *lines: tuple[str | None, str, int | None, int | None],
        units: Sequence[str | None] | None = None,
    ) -> None:
        """アップロードし、受付・読取（素通り）を済ませ、明細と取引先を入れて照合の task を待つ。

        明細は (品番, 品名, 数量, 単価)。単位は `units`（行ごと。省けばすべて「個」）。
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
                        " VALUES (:t, :o, :n, :c, :name, :q, :u, :p)"
                    ),
                    {
                        "t": w.tenant_id,
                        "o": w.order_id,
                        "n": n,
                        "c": code,
                        "name": name,
                        "q": qty,
                        "u": units[n - 1] if units is not None else "個",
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
    assert run.input["match_margin_min"] == 0.05  # 会社の設定の既定値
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


def test_margin_of_exactly_the_minimum_decides(m: M) -> None:
    """1位と2位の差がちょうど基準（0.05）なら決める（float4 の誤差で 0.0499… になっても）。"""
    m.criteria(match_margin_min=0.05)
    bolt = m.product("P-1001", "六角ボルト M8x30", vector=vec(0.85))
    m.product("P-1006", "六角穴付きボルト M6x25", vector=vec(0.80, -1))
    m.llm.add_vectors({query_text(None, "ボルト"): QUERY})
    m.reach_matching((None, "ボルト", 10, None))

    m.world.deliver_next()

    assert m.world.order().review_reasons == []
    assert m.lines()[0].product_id == bolt


def test_decision_uses_unrounded_similarity(m: M) -> None:
    """判断は丸める前の類似度で行う（保存する候補の類似度だけ小数4桁に丸める）。

    差 0.04996 は丸めると 0.0500、類似度 0.49996 は丸めると 0.5000 になるが、どちらも決めない。"""
    m.criteria(match_margin_min=0.05, match_similarity_min=0.5)
    m.product("P-1001", "六角ボルト M8x30", vector=vec(0.85))
    m.product("P-1006", "六角穴付きボルト M6x25", vector=vec(0.80004, -1))
    # 2行目は別の向き（軸 3）で比べる: ベアリングだけが 0.49996、ほかは 0
    bearing = [0.0] * DIM
    bearing[3], bearing[4] = 0.49996, math.sqrt(1 - 0.49996**2)
    axis3 = [0.0] * DIM
    axis3[3] = 1.0
    m.product("P-2001", "ベアリング 6204ZZ", vector=bearing)
    m.llm.add_vectors({query_text(None, "ボルト"): QUERY, query_text(None, "軸受"): axis3})
    m.reach_matching((None, "ボルト", 10, None), (None, "軸受", 10, None))

    m.world.deliver_next()

    assert m.world.order().review_reasons == [
        UNDECIDED_1,
        "2行目の品番を決めきれませんでした。候補から選んでください。",
    ]
    first, second = m.lines()
    assert [(c["code"], c["score"]) for c in first.match_candidates[:2]] == [
        ("P-1001", 0.85),
        ("P-1006", 0.8),
    ]
    assert (second.product_id, second.match_candidates[0]["code"]) == (None, "P-2001")
    assert second.match_candidates[0]["score"] == 0.5


def test_margin_is_a_tenant_setting(m: M) -> None:
    """1位と2位の差の基準は会社の設定（`review_criteria.match_margin_min`、既定 0.05）。"""
    m.criteria(match_margin_min=0.01)
    bolt = m.product("P-1001", "六角ボルト M8x30", vector=vec(0.80))
    m.product("P-1006", "六角穴付きボルト M6x25", vector=vec(0.78, -1))
    m.llm.add_vectors({query_text(None, "ボルト"): QUERY})
    m.reach_matching((None, "ボルト", 10, None))

    m.world.deliver_next()

    assert m.world.order().review_reasons == []
    assert m.lines()[0].product_id == bolt
    assert m.runs()[0].input["match_margin_min"] == 0.01


@pytest.mark.parametrize(
    ("first", "second", "line"),
    [
        # 正規化した品番が2件と一致（品名はどちらとも違う）
        (("P-1001", "六角ボルト M8x30"), ("p-1001", "六角ボルト（箱）"), ("P-1001", "ボルト")),
        # 品名が2件と一致（同じ品名の品番が2つ）
        (
            ("P-1001", "六角ボルト M8x30"),
            ("P-1013", "六角ボルト M8x30"),
            (None, "六角ボルト M8x30"),
        ),
    ],
    ids=["two_codes", "two_names"],
)
def test_two_exact_matches_go_to_vector_search(
    m: M, first: tuple[str, str], second: tuple[str, str], line: tuple[str | None, str]
) -> None:
    chosen = m.product(*first, vector=vec(0.95))
    m.product(*second, vector=vec(0.70, -1))
    q = query_text(*line)
    m.llm.add_vectors({q: QUERY})
    m.reach_matching((*line, 10, None))

    m.world.deliver_next()

    assert m.query_calls() == [[q]]
    assert m.lines()[0].product_id == chosen
    assert m.runs()[0].output["lines"][0]["method"] == "vector"


# ---- 同じ品名の品番が2つ（評価の原因3） ----

BOLT = "六角ボルト M8x30"


def _same_name_pair(m: M) -> tuple[UUID, UUID]:
    """同じ品名で単位・単価の違う品番2つ（本 12円・箱 1100円）。埋め込みは箱が少し上。"""
    piece = m.product("P-1001", BOLT, unit="本", unit_price=12, vector=vec(0.802))
    box = m.product("P-1013", BOLT, unit="箱", unit_price=1100, vector=vec(0.807, -1))
    m.product("P-1008", "六角ボルト M10x30", unit="本", unit_price=20, vector=vec(0.765, 1, 2))
    return piece, box


@pytest.mark.parametrize(
    ("unit", "price", "chosen", "other"),
    [("本", 12, "P-1001", "P-1013"), ("箱", 1100, "P-1013", "P-1001")],
)
def test_same_name_products_are_told_apart_by_unit_and_price(
    m: M, unit: str, price: int, chosen: str, other: str
) -> None:
    """単位と単価の両方が合う品番が1件だけなら決める。もう1つの品番も候補に残す（人が見比べる）。"""
    piece, box = _same_name_pair(m)
    m.reach_matching((None, f" {BOLT} ", 10, price), units=[f"{unit} "])

    assert m.world.deliver_next() == "committed"

    assert m.world.order().review_reasons == []
    [line] = m.lines()
    assert line.product_id == {"P-1001": piece, "P-1013": box}[chosen]
    assert _candidates(line) == [(chosen, 1.0), (other, 1.0)]
    assert m.runs()[0].output["lines"][0]["method"] == "name"
    assert m.llm.embed_calls == []


def test_same_name_products_are_not_told_apart_by_unit_alone(m: M) -> None:
    """単価の無い明細は、単位が1つの品番にだけ合っても決めない（単位だけで黙って決めない）。
    ベクトル検索に回し、上位3件に入らなかった同じ品名の品番も候補に足す（類似度の高い順の後ろに）。"""
    piece = m.product("P-1001", BOLT, unit="本", unit_price=12, vector=vec(0.70))
    m.product("P-1013", BOLT, unit="箱", unit_price=1100, vector=vec(0.807, -1))
    m.product("P-1008", "六角ボルト M10x30", unit="本", unit_price=20, vector=vec(0.765, 1, 2))
    m.product("P-1009", "六角ボルト M8x35", unit="本", unit_price=14, vector=vec(0.75, 1, 3))
    q = query_text(None, BOLT)
    m.llm.add_vectors({q: QUERY})
    m.reach_matching((None, BOLT, 10, None), units=["本"])

    assert m.world.deliver_next() == "committed"

    assert m.query_calls() == [[q]]
    assert m.world.order().review_reasons == [UNDECIDED_1]
    [line] = m.lines()
    assert line.product_id is None
    # 同じ品名の品番は、画面のカード（先頭の3件）に出るよう、3件目より前に置く
    assert _candidates(line) == [
        ("P-1013", 0.807),
        ("P-1001", 0.7),
        ("P-1008", 0.765),
        ("P-1009", 0.75),
    ]
    assert line.match_candidates[1]["product_id"] == str(piece)
    out = m.runs()[0].output["lines"][0]
    assert out["method"] == "undecided"
    assert [c["code"] for c in out["candidates"]] == ["P-1013", "P-1001", "P-1008", "P-1009"]


def test_vector_decision_keeps_same_name_products_in_candidates(m: M) -> None:
    """ベクトル検索で決めても、上位3件に入らなかった同じ品名の品番を候補に足す。"""
    m.product("P-1001", BOLT, unit="本", unit_price=12, vector=vec(0.60))
    box = m.product("P-1013", BOLT, unit="箱", unit_price=1100, vector=vec(0.95, -1))
    m.product("P-1008", "六角ボルト M10x30", unit="本", unit_price=20, vector=vec(0.70, 1, 2))
    m.product("P-1009", "六角ボルト M8x35", unit="本", unit_price=14, vector=vec(0.65, 1, 3))
    m.llm.add_vectors({query_text(None, BOLT): QUERY})
    m.reach_matching((None, BOLT, 10, None), units=[None])

    assert m.world.deliver_next() == "committed"

    [line] = m.lines()
    assert line.product_id == box
    assert [c for c, _ in _candidates(line)] == ["P-1013", "P-1001", "P-1008", "P-1009"]
    assert m.runs()[0].output["lines"][0]["method"] == "vector"


def test_same_name_sibling_within_first_three(m: M) -> None:
    """類似度で4番目以降になる同じ品名の品番も、先頭の3件に入れる（画面は3件しか出さない）。
    1位（決める品番）は先頭のまま、同じ品名の品番が続き、残りは類似度の順。"""
    m.product("P-2001", "六角ナット M8", vector=vec(0.90))  # 1位は別の品名
    m.product("P-2002", "六角ナット M10", vector=vec(0.85, 1))
    m.product("P-2003", "六角ナット M6", vector=vec(0.84, 2))
    m.product("P-1001", BOLT, unit="本", unit_price=12, vector=vec(0.60, 3))
    m.product("P-1013", BOLT, unit="箱", unit_price=1100, vector=vec(0.55, 4))
    m.llm.add_vectors({query_text(None, BOLT): QUERY})
    m.reach_matching((None, BOLT, 10, None), units=["本"])

    assert m.world.deliver_next() == "committed"

    [line] = m.lines()
    codes = [c for c, _ in _candidates(line)]
    assert codes[0] == "P-2001"
    assert set(codes[:3]) >= {"P-1001", "P-1013"}
    assert codes == ["P-2001", "P-1001", "P-1013", "P-2002", "P-2003"]


@pytest.mark.parametrize(
    ("unit", "price"),
    [
        (None, None),  # 単位が読めていない
        ("ケース", None),  # どちらの単位とも違う
        ("本", None),  # 単位は1つに合うが、単価が無い（単位だけでは決めない）
        ("箱", None),
        ("本", 15),  # 単位は1つに合うが、単価がその品番と違う
        ("本", 1100),  # 単価は箱に合うが、単位は本
    ],
    ids=[
        "no_unit",
        "other_unit",
        "unit_alone_piece",
        "unit_alone_box",
        "price_differs",
        "price_of_the_other",
    ],
)
def test_same_name_products_not_told_apart_still_need_review(
    m: M, unit: str | None, price: int | None
) -> None:
    _same_name_pair(m)
    m.llm.add_vectors({query_text(None, BOLT): QUERY})
    m.reach_matching((None, BOLT, 10, price), units=[unit])

    assert m.world.deliver_next() == "committed"

    order = m.world.order()
    assert (order.stage, order.status) == ("matching", "needs_review")
    assert order.review_reasons == [UNDECIDED_1]
    [line] = m.lines()
    assert line.product_id is None
    assert _candidates(line) == [("P-1013", 0.807), ("P-1001", 0.802), ("P-1008", 0.765)]
    assert m.runs()[0].output["lines"][0]["method"] == "undecided"


def test_same_unit_on_both_same_name_products_still_needs_review(m: M) -> None:
    m.product("P-1001", BOLT, unit="本", unit_price=12, vector=vec(0.802))
    m.product("P-1013", BOLT, unit="本", unit_price=1100, vector=vec(0.807, -1))
    m.llm.add_vectors({query_text(None, BOLT): QUERY})
    m.reach_matching((None, BOLT, 10, None), units=["本"])

    m.world.deliver_next()

    assert m.world.order().review_reasons == [UNDECIDED_1]
    assert m.lines()[0].product_id is None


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


def test_human_chosen_line_still_gets_quantity_and_price_checks(m: M) -> None:
    """人が選んだ品番（`product_locked`）の明細も、数量と単価を確かめる。"""
    bolt = m.product("P-1001", "六角ボルト M8x30", unit_price=12)
    m.past_order(m.customer_id, "confirmed", (bolt, 10))
    m.reach_matching((None, "知らない品名", 50, 15))
    with m.db.begin() as c:
        c.execute(
            text(
                "UPDATE order_lines SET product_id = :p, product_locked = true WHERE order_id = :o"
            ),
            {"p": bolt, "o": m.world.order_id},
        )

    m.world.deliver_next()

    assert m.world.order().review_reasons == [
        "1行目の数量が、この取引先のいつもの量（平均 10）より"
        "大きく外れています。確かめてください。",
        "1行目の単価が品番マスタ（12円）と違います。確かめてください。",
    ]
    assert m.llm.embed_calls == []
    [line] = m.lines()
    assert (line.product_id, line.product_locked) == (bolt, True)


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


def test_embedding_batch_saving_nothing_retries_the_stage(
    m: M, monkeypatch: pytest.MonkeyPatch
) -> None:
    """1回の埋め込みの保存が0件（呼び出しの間に品名が変わった）なら、一部だけ埋め込まれた品番で
    探さずに、段階を再試行にする。次の配信で、変わった品番を埋め込み直してから探す。"""
    w = m.world
    w.deps.settings = w.deps.settings.model_copy(update={"embedding_batch_size": 1})
    m.product("P-1001", "六角ボルト M8x30", vector=vec(0.60))
    washer = m.product("P-1002", "ステンレスワッシャー M8", vector=vec(0.70, -1))
    m.llm.add_vectors(
        {"P-1002 平ワッシャー M8": vec(0.95, -1), query_text(None, "ワッシャー"): QUERY}
    )

    def rename() -> None:
        with m.db.begin() as c:
            c.execute(
                text("UPDATE products SET name = '平ワッシャー M8' WHERE id = :p"), {"p": washer}
            )

    m.during_embed(monkeypatch, "document", 2, rename)
    m.reach_matching((None, "ワッシャー", 10, None))

    assert w.deliver_next() == "retry"
    assert m.query_calls() == []  # 一部だけ埋め込まれた品番では探さない
    assert m.lines()[0].product_id is None
    w.clock.advance(1)
    assert w.deliver_next() == "committed"

    assert m.document_calls() == [
        ["P-1001 六角ボルト M8x30"],
        ["P-1002 ステンレスワッシャー M8"],
        ["P-1002 平ワッシャー M8"],
    ]
    assert m.embedded(washer).embedded_text == "P-1002 平ワッシャー M8"
    assert m.lines()[0].product_id == washer


def test_candidate_added_after_reading_the_master_is_kept(
    m: M, monkeypatch: pytest.MonkeyPatch
) -> None:
    """読んだ時点の品番の一覧に無い品番がベクトル検索で見つかっても、候補から落とさない
    （品番・品名・単価は検索の問い合わせで取る）。単価の確かめもその品番で行う。"""
    m.product("P-1001", "六角ボルト M8x30", vector=vec(0.60))
    added: list[UUID] = []

    def add_product() -> None:
        with m.db.begin() as c:
            added.append(
                c.execute(
                    text(
                        "INSERT INTO products (tenant_id, code, name, unit, unit_price, kind,"
                        " embedding, embedded_text) VALUES (:t, 'P-1099', '新しいボルト', '個',"
                        " 30, 'stock', CAST(:e AS vector), 'P-1099 新しいボルト') RETURNING id"
                    ),
                    {"t": m.world.tenant_id, "e": json.dumps(vec(0.95, -1))},
                ).scalar_one()
            )

    m.during_embed(monkeypatch, "query", 1, add_product)
    m.llm.add_vectors({query_text(None, "ボルト"): QUERY})
    m.reach_matching((None, "ボルト", 10, 25))

    m.world.deliver_next()

    [line] = m.lines()
    assert line.product_id == added[0]
    assert line.match_candidates[0] == {
        "product_id": str(added[0]),
        "code": "P-1099",
        "name": "新しいボルト",
        "score": 0.95,
    }
    assert m.world.order().review_reasons == [
        "1行目の単価が品番マスタ（30円）と違います。確かめてください。"
    ]


def test_embedding_tokens_unknown_are_recorded_as_null(m: M) -> None:
    """埋め込みの応答にトークン数が無ければ、0 ではなく null を残す（費用は「不明」）。"""
    llm = ScriptedLlm(embed_tokens_per_text=None)
    m.world.deps.handlers = {
        **PASSTHROUGH_HANDLERS,
        Stage.matching: build_handlers(m.world.deps, llm)[Stage.matching],
    }
    m.llm = llm
    m.product("P-1001", "六角ボルト M8x30", vector=vec(0.95))
    m.llm.add_vectors({query_text(None, "ボルト"): QUERY})
    m.reach_matching((None, "ボルト", 10, None))

    m.world.deliver_next()

    [run] = m.runs()
    assert (run.model, run.input_tokens, run.output_tokens) == (EMBED_MODEL, None, 0)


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
