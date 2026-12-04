"""読取係（extraction）: 注文番号・希望納期・明細を読み、基準に届かない項目で止める。"""

import io
import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import pytest
from conftest import World
from PIL import Image
from sqlalchemy import Engine, Row, text

from juhacchu.llm.port import LlmOutputError
from juhacchu.pipeline.build import build_handlers
from juhacchu.pipeline.extraction import PROMPT, PROMPT_VERSION, Clean, ExtractionOutput, clean
from juhacchu.pipeline.stages import Stage
from juhacchu.testing.fakes import ScriptedLlm, SimulatedCrash

RESPONSES = Path(__file__).parent / "llm_responses"


def response(name: str) -> str:
    return (RESPONSES / f"extraction_{name}.json").read_text()


class Ex:
    def __init__(self, world: World, llm: ScriptedLlm, db: Engine) -> None:
        self.world, self.llm, self.db = world, llm, db
        self.started = False

    def script(self, *items: str | Exception) -> None:
        self.llm.add(self.world.deps.settings.extraction_model, ExtractionOutput, *items)

    def start(self) -> None:
        """アップロードして受付（素通り）を済ませ、読取の task を待つ状態にする（1回だけ）。"""
        if self.started:
            return
        self.started = True
        self.world.upload()
        assert self.world.deliver_next() == "committed"

    def lines(self) -> list[Row[Any]]:
        with self.db.connect() as c:
            return list(
                c.execute(
                    text("SELECT * FROM order_lines WHERE order_id = :o ORDER BY line_no"),
                    {"o": self.world.order_id},
                ).all()
            )

    def customer(self) -> UUID:
        """取引先を作り、この注文の取引先にする（取引先が決まった状態）。注文を作るため受付も済ませる。"""
        self.start()
        with self.db.begin() as c:
            customer_id = c.execute(
                text(
                    "INSERT INTO customers (tenant_id, code, name) VALUES (:t, 'C-1', '甲商事')"
                    " RETURNING id"
                ),
                {"t": self.world.tenant_id},
            ).scalar_one()
            c.execute(
                text("UPDATE orders SET customer_id = :c WHERE id = :o"),
                {"c": customer_id, "o": self.world.order_id},
            )
        return customer_id

    def past(
        self,
        customer_id: UUID,
        order_number: str | None,
        *,
        status: str = "confirmed",
        priced: bool = True,
        days_ago: int = 1,
    ) -> int:
        """過去の注文を足す（受注番号を返す）。確定した注文は確定が days_ago 日前。"""
        with self.db.begin() as c:
            receipt_no = c.execute(
                text(
                    "UPDATE tenants SET next_receipt_no = next_receipt_no + 1"
                    " WHERE id = :t RETURNING next_receipt_no - 1"
                ),
                {"t": self.world.tenant_id},
            ).scalar_one()
            document_id = c.execute(
                text(
                    "INSERT INTO documents"
                    " (tenant_id, source, storage_path, content_type, page_count, sha256)"
                    " VALUES (:t, 'upload', 'x', 'application/pdf', 1, :sha) RETURNING id"
                ),
                {"t": self.world.tenant_id, "sha": uuid4().hex},
            ).scalar_one()
            order_id = c.execute(
                text(
                    "INSERT INTO orders (tenant_id, receipt_no, document_id, stage, status,"
                    " customer_id, order_number, confirmed_at)"
                    " VALUES (:t, :r, :d, 'done', :s, :c, :n, :at) RETURNING id"
                ),
                {
                    "t": self.world.tenant_id,
                    "r": receipt_no,
                    "d": document_id,
                    "s": status,
                    "c": customer_id,
                    "n": order_number,
                    "at": datetime(2026, 11, 30, tzinfo=UTC) - timedelta(days=days_ago),
                },
            ).scalar_one()
            c.execute(
                text(
                    "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name, unit_price)"
                    " VALUES (:t, :o, 1, 'ボルト', :p)"
                ),
                {"t": self.world.tenant_id, "o": order_id, "p": 25 if priced else None},
            )
        return receipt_no

    def settings(self, minimum: float) -> None:
        with self.db.begin() as c:
            c.execute(
                text(
                    "UPDATE tenants SET settings = jsonb_build_object('review_criteria',"
                    " jsonb_build_object('extraction_confidence_min', CAST(:m AS float)))"
                    " WHERE id = :t"
                ),
                {"m": minimum, "t": self.world.tenant_id},
            )


@pytest.fixture
def ex(world: World, operator_engine: Engine) -> Ex:
    llm = ScriptedLlm()
    world.deps.llm = llm
    handlers = build_handlers(world.deps, llm)
    from juhacchu.pipeline.handlers import PASSTHROUGH_HANDLERS

    world.deps.handlers = {**PASSTHROUGH_HANDLERS, Stage.extraction: handlers[Stage.extraction]}
    return Ex(world, llm, operator_engine)


def test_clean_order_advances_to_matching(ex: Ex) -> None:
    w = ex.world
    ex.script(response("clean"))
    ex.start()
    assert w.deliver_next() == "committed"

    order = w.order()
    assert (order.stage, order.status) == ("matching", "queued")
    assert order.review_reasons == []
    assert order.order_number == "PO-1001"
    assert str(order.requested_date) == "2026-12-20"
    assert order.header_confidence == {"order_number": 0.97, "requested_date": 0.96}
    lines = ex.lines()
    assert [
        (r.line_no, r.raw_name, r.raw_code, r.quantity, r.unit, r.unit_price) for r in lines
    ] == [
        (1, "六角ボルト M8x30", "BLT-M8-30", 100, "個", 25),
        (2, "平ワッシャ M8", "WSH-M8", 200, "個", 8),
    ]
    assert lines[0].confidence == {
        "raw_name": 0.95,
        "raw_code": 0.95,
        "quantity": 0.95,
        "unit": 0.95,
        "unit_price": 0.95,
    }
    [call] = ex.llm.calls
    assert call.timeout_seconds == 570
    assert Image.open(io.BytesIO(call.images[0])).format == "PNG"
    assert "20" in call.prompt


def test_prompt_received_date_is_japan_time(ex: Ex) -> None:
    w = ex.world
    ex.script(response("clean"))
    ex.start()
    with ex.db.begin() as c:
        c.execute(
            text(
                "UPDATE documents SET received_at = :r"
                " WHERE id = (SELECT document_id FROM orders WHERE id = :o)"
            ),
            {"r": datetime(2026, 12, 31, 20, 0, tzinfo=UTC), "o": w.order_id},
        )
    w.deliver_next()
    assert "2027-01-01" in ex.llm.calls[0].prompt


def test_prompt_year_rule_includes_the_received_day_itself() -> None:
    """年の無い日付は「受け取った日以降」で補う（受け取った当日の納期もありうる）。"""
    assert "受け取った日以降の、最も近い日" in PROMPT
    assert "より後" not in PROMPT
    assert PROMPT_VERSION != "extraction-2026-12-04"  # 文を変えたので版を上げる


def test_low_confidence_needs_review(ex: Ex) -> None:
    w = ex.world
    ex.script(response("low_confidence"))
    ex.start()
    w.deliver_next()
    order = w.order()
    assert (order.stage, order.status) == ("extraction", "needs_review")
    assert order.review_reasons == ["1行目の品名が読み取りにくいため、確かめてください。"]
    assert len(ex.lines()) == 2  # 止まっても読めた分は残す


def test_missing_quantity_needs_review(ex: Ex) -> None:
    w = ex.world
    ex.script(response("missing_quantity"))
    ex.start()
    w.deliver_next()
    order = w.order()
    assert order.status == "needs_review"
    assert order.review_reasons == ["1行目の数量が読み取れませんでした。数量を入れてください。"]
    assert ex.lines()[0].quantity is None


def test_no_lines_needs_review(ex: Ex) -> None:
    w = ex.world
    ex.script(response("no_lines"))
    ex.start()
    w.deliver_next()
    assert w.order().review_reasons == ["明細を読み取れませんでした。原本を確かめてください。"]


def test_null_name_is_stored_empty_and_flagged(ex: Ex) -> None:
    w = ex.world
    ex.script(response("clean").replace('"六角ボルト M8x30"', "null", 1))
    ex.start()
    assert w.deliver_next() == "committed"
    assert ex.lines()[0].raw_name == ""
    assert w.order().review_reasons == ["1行目の品名が読み取りにくいため、確かめてください。"]


def test_header_low_confidence_reasons(ex: Ex) -> None:
    w = ex.world
    ex.script(response("clean").replace("0.97", "0.5").replace("0.96", "0.4"))
    ex.start()
    w.deliver_next()
    assert w.order().review_reasons == [
        "注文番号が読み取りにくいため、確かめてください。",
        "希望納期が読み取りにくいため、確かめてください。",
    ]


def test_threshold_comes_from_tenant_settings(ex: Ex) -> None:
    w = ex.world
    ex.settings(0.5)
    ex.script(response("low_confidence"))  # 品名 0.6
    ex.start()
    w.deliver_next()
    order = w.order()
    assert (order.stage, order.status) == ("matching", "queued")
    assert order.review_reasons == []


def test_extraction_is_idempotent_replaces_lines(ex: Ex) -> None:
    w = ex.world
    ex.script(response("clean"), response("clean"))
    ex.start()
    task = w.queue.tasks_for_stage("extraction")[0]
    with pytest.raises(SimulatedCrash):
        w.deliver_next(crash_at="after_commit")
    w.clock.advance(1)
    w.queue.tasks.append(task)
    assert w.deliver_next() == "already_done"
    assert len(ex.lines()) == 2


def test_rerun_replaces_existing_lines(ex: Ex) -> None:
    """やり直し（再読取）では、古い明細を消して入れ直す。"""
    w = ex.world
    ex.script(response("clean"))
    ex.start()
    with ex.db.begin() as c:
        c.execute(
            text(
                "INSERT INTO order_lines (tenant_id, order_id, line_no, raw_name)"
                " VALUES (:t, :o, 9, 'old')"
            ),
            {"t": w.tenant_id, "o": w.order_id},
        )
    w.deliver_next()
    assert [r.line_no for r in ex.lines()] == [1, 2]


def test_extraction_unparseable_response_is_a_stage_failure(ex: Ex) -> None:
    w = ex.world
    ex.script(response("unparseable"), LlmOutputError("blocked"), "")
    ex.start()
    outcomes: list[str] = []
    for _ in range(3):
        w.clock.advance(1)
        outcomes.append(w.deliver_next())
    assert outcomes == ["retry", "retry", "retry"]
    assert ex.lines() == []
    assert w.order().status != "needs_review"


def test_prompt_version_recorded(ex: Ex) -> None:
    ex.script(response("clean"))
    ex.start()
    ex.world.deliver_next()
    with ex.db.connect() as c:
        run = c.execute(
            text("SELECT input FROM stage_runs WHERE order_id = :o AND stage = 'extraction'"),
            {"o": ex.world.order_id},
        ).one()
    assert run.input["prompt_version"] == PROMPT_VERSION


def _clean_json() -> dict[str, Any]:
    return json.loads(response("clean"))


def test_duplicate_line_numbers_are_renumbered(ex: Ex) -> None:
    w = ex.world
    data = _clean_json()
    data["lines"][1]["line_no"] = 1
    data["lines"][0]["quantity"]["value"] = None
    ex.script(json.dumps(data))
    ex.start()
    assert w.deliver_next() == "committed"
    assert [(r.line_no, r.raw_name) for r in ex.lines()] == [
        (1, "六角ボルト M8x30"),
        (2, "平ワッシャ M8"),
    ]
    assert w.order().review_reasons == ["1行目の数量が読み取れませんでした。数量を入れてください。"]


def test_out_of_range_quantity_and_price_go_to_review(ex: Ex) -> None:
    w = ex.world
    data = _clean_json()
    data["lines"][0]["quantity"]["value"] = 4_912_345_678_901
    data["lines"][1]["unit_price"]["value"] = -8
    ex.script(json.dumps(data))
    ex.start()
    assert w.deliver_next() == "committed"
    lines = ex.lines()
    assert (lines[0].quantity, lines[1].unit_price) == (None, None)
    assert w.order().review_reasons == [
        "1行目の数量が読み取れませんでした。数量を入れてください。",
        "2行目の単価が読み取りにくいため、確かめてください。",
    ]


def test_invalid_requested_date_goes_to_review(ex: Ex) -> None:
    w = ex.world
    data = _clean_json()
    data["requested_date"]["value"] = "2026-02-30"
    ex.script(json.dumps(data))
    ex.start()
    assert w.deliver_next() == "committed"
    order = w.order()
    assert order.requested_date is None
    assert order.review_reasons == ["希望納期が読み取りにくいため、確かめてください。"]


def test_confidence_is_clamped(ex: Ex) -> None:
    w = ex.world
    data = _clean_json()
    data["order_number"]["confidence"] = 1.7
    data["lines"][0]["unit"]["confidence"] = -2
    ex.script(json.dumps(data))
    ex.start()
    w.deliver_next()
    assert w.order().header_confidence["order_number"] == 1.0
    assert ex.lines()[0].confidence["unit"] == 0.0


def test_every_page_is_sent_preprocessed(ex: Ex) -> None:
    w = ex.world
    ex.script(response("clean"))
    buf = io.BytesIO()
    frames = [Image.new("RGB", (300, 400), c) for c in ("white", "white", "white")]
    frames[0].save(buf, format="TIFF", save_all=True, append_images=frames[1:])
    w.upload(buf.getvalue())
    assert w.deliver_next() == "committed"
    w.deliver_next()
    [call] = ex.llm.calls
    assert len(call.images) == 3
    assert all(Image.open(io.BytesIO(i)).mode == "L" for i in call.images)


def _extraction_output(ex: Ex) -> dict[str, Any]:
    with ex.db.connect() as c:
        return c.execute(
            text(
                "SELECT output FROM stage_runs"
                " WHERE order_id = :o AND stage = 'extraction' AND outcome = 'committed'"
            ),
            {"o": ex.world.order_id},
        ).scalar_one()


def test_raw_llm_output_kept_in_stage_run(ex: Ex) -> None:
    """評価の誤りの分析用に、AI の答え（clean の前）を stage_runs.output の `llm` に残す。

    clean が空にした値（読めない日付・範囲外の数量）も、AI が答えたままの値で残る。画像は残さない。
    """
    data = _clean_json()
    data["requested_date"]["value"] = "2026-02-30"
    data["lines"][0]["quantity"]["value"] = 0
    ex.script(json.dumps(data))
    ex.start()
    assert ex.world.deliver_next() == "committed"
    output = _extraction_output(ex)
    assert set(output) == {"line_count", "threshold", "llm"}
    assert output["line_count"] == 2
    assert output["llm"] == ExtractionOutput.model_validate(data).model_dump(mode="json")
    assert output["llm"]["requested_date"] == {"value": "2026-02-30", "confidence": 0.96}
    assert output["llm"]["lines"][0]["quantity"]["value"] == 0
    assert ex.lines()[0].quantity is None  # 業務テーブルは clean の後の値のまま


# ---- 紙に印字の無い品番・単価（評価の原因1） ----


def _cleaned(data: dict[str, Any], threshold: float = 0.85) -> Clean:
    return clean(ExtractionOutput.model_validate(data), threshold)


def _blank(value: object = None, confidence: float = 0.0) -> dict[str, object]:
    return {"value": value, "confidence": confidence}


def test_unprinted_code_and_price_are_not_flagged() -> None:
    """品番の欄が空の行・単価の欄が無い注文（どの行にも単価が無い）で、AI が value null・
    確信度 0 を返しても止めない（品番は品名で照合し、単価の確かめは単価があるときだけ）。"""
    data = _clean_json()
    data["lines"][0]["raw_code"] = _blank()
    data["lines"][0]["unit_price"] = _blank()
    data["lines"][1]["raw_code"] = _blank(confidence=0.3)
    data["lines"][1]["unit_price"] = _blank(confidence=0.4)
    cleaned = _cleaned(data)
    assert cleaned.reasons == []
    first, second = cleaned.lines
    assert (first.raw_code, first.unit_price) == (None, None)
    assert (second.raw_code, second.unit_price) == (None, None)
    # 値の無い品番・単価の確信度は残さない（画面が「確信度が低め」と出さないように）
    assert first.confidence == {"raw_name": 0.95, "quantity": 0.95, "unit": 0.95}
    assert set(second.confidence) == {"raw_name", "quantity", "unit"}


@pytest.mark.parametrize("confidence", [0.0, 0.99])
def test_missing_price_is_flagged_when_another_line_has_a_price(confidence: float) -> None:
    """単価のある行がほかにある注文（単価の欄がある）で、単価が空の行は止める（確信度に依らず）。
    品番は今のまま: 空の品番は止めない。"""
    data = _clean_json()
    data["lines"][0]["unit_price"] = _blank(confidence=confidence)
    data["lines"][0]["raw_code"] = _blank()
    cleaned = _cleaned(data)
    assert cleaned.reasons == ["1行目の単価が読み取りにくいため、確かめてください。"]
    first, second = cleaned.lines
    assert (first.unit_price, second.unit_price) == (None, data["lines"][1]["unit_price"]["value"])
    assert first.confidence["unit_price"] == confidence
    assert "raw_code" not in first.confidence


def test_printed_code_and_price_with_low_confidence_are_still_flagged() -> None:
    data = _clean_json()
    data["lines"][0]["raw_code"] = _blank("BLT-M8-30", 0.3)
    data["lines"][1]["unit_price"] = _blank(8, 0.2)
    assert _cleaned(data).reasons == [
        "1行目の品番が読み取りにくいため、確かめてください。",
        "2行目の単価が読み取りにくいため、確かめてください。",
    ]


def test_other_empty_fields_are_still_flagged() -> None:
    """値の無い品番・単価のほかは今のまま: 数量・品名・単位・見出しは、空でも確信度が低ければ
    止める。"""
    data = _clean_json()
    data["order_number"] = _blank()
    data["requested_date"] = _blank()
    data["lines"][0]["quantity"] = _blank()
    data["lines"][0]["unit"] = _blank()
    data["lines"][1]["raw_name"] = _blank()
    assert _cleaned(data).reasons == [
        "注文番号が読み取りにくいため、確かめてください。",
        "希望納期が読み取りにくいため、確かめてください。",
        "1行目の数量が読み取れませんでした。数量を入れてください。",
        "1行目の単位が読み取りにくいため、確かめてください。",
        "2行目の品名が読み取りにくいため、確かめてください。",
    ]


def test_order_without_code_and_price_columns_goes_on_to_matching(ex: Ex) -> None:
    w = ex.world
    data = _clean_json()
    for line in data["lines"]:
        line["raw_code"] = _blank()
        line["unit_price"] = _blank()
    ex.script(json.dumps(data))
    ex.start()
    assert w.deliver_next() == "committed"
    order = w.order()
    assert (order.stage, order.status) == ("matching", "queued")
    assert order.review_reasons == []
    assert [(r.raw_code, r.unit_price, set(r.confidence)) for r in ex.lines()] == [
        (None, None, {"raw_name", "quantity", "unit"})
    ] * 2


# ---- 品名と品番の境目（評価の原因2） ----


def test_prompt_takes_the_code_only_from_a_code_column_or_a_marked_code() -> None:
    assert "品番（raw_code）は" in PROMPT
    assert "品番の欄に書かれた値か、品名とは別に品番と分かる形で書かれた値" in PROMPT
    assert "品名の中の型番・寸法・規格" in PROMPT
    assert "印字された品名を省かずにそのまま" in PROMPT
    assert "品名とは別に書かれた品番（括弧で囲んだ品番など）は、品名に含めない" in PROMPT
    assert PROMPT_VERSION != "extraction-2026-12-05"  # 文を変えたので版を上げる


@pytest.mark.parametrize(
    ("name", "code", "expected"),
    [
        ("Oリング P-20 [P-2008]", "P-2008", "Oリング P-20"),
        ("六角ボルト M8x35（Ｐ－１００７）", "P-1007", "六角ボルト M8x35"),
        ("特注シャフト φ20 L150 【p-3002】 ", "P-3002", "特注シャフト φ20 L150"),
        # 括弧の中が読んだ品番と違う・品番が無いなら、品名の一部として残す
        ("六角ボルト M8x35 [P-1001]", "P-1007", "六角ボルト M8x35 [P-1001]"),
        ("ゴムブッシュ (φ12)", None, "ゴムブッシュ (φ12)"),
        ("[P-2008]", "P-2008", "[P-2008]"),  # 品名が空になるなら除かない
    ],
)
def test_bracketed_code_is_kept_out_of_the_name(name: str, code: str | None, expected: str) -> None:
    data = _clean_json()
    data["lines"][0]["raw_name"] = _blank(name, 0.95)
    data["lines"][0]["raw_code"] = _blank(code, 0.95)
    [first, _] = _cleaned(data).lines
    assert (first.raw_name, first.raw_code) == (expected, code)


# ---- 読み誤りへの守り（取引先の過去の注文と比べる。pipeline/guards.py） ----

FORM_REASON = (
    "注文番号「PO-1001」が、この取引先のいつもの形（例: A-0003）と違います。確かめてください。"
)


def _history(ex: Ex, customer_id: UUID, numbers: Sequence[str | None], **kw: Any) -> None:
    for days_ago, n in enumerate(numbers, start=1):  # 先頭がいちばん新しい
        ex.past(customer_id, n, days_ago=days_ago, **kw)


def test_order_number_guard_needs_the_customer_decided(ex: Ex) -> None:
    ex.script(response("clean"))
    ex.start()
    ex.world.deliver_next()
    assert ex.world.order().review_reasons == []  # 取引先が無ければ何も言わない


def test_order_number_guard_flags_a_new_shape_and_stops(ex: Ex) -> None:
    w = ex.world
    _history(ex, ex.customer(), ["A-0003", "A-0002", "A-0001"])
    ex.script(response("clean"))
    ex.start()
    assert w.deliver_next() == "committed"
    order = w.order()
    assert (order.stage, order.status) == ("extraction", "needs_review")
    assert order.review_reasons == [FORM_REASON]


def test_order_number_guard_is_quiet_with_a_known_shape_or_little_history(ex: Ex) -> None:
    w = ex.world
    customer = ex.customer()
    _history(ex, customer, ["PO-0003", "PO-0002"])  # 2件では言わない
    ex.script(response("clean"))
    ex.start()
    w.deliver_next()
    assert w.order().review_reasons == []


def test_order_number_guard_uses_only_confirmed_orders(ex: Ex) -> None:
    w = ex.world
    customer = ex.customer()
    _history(ex, customer, ["A-0003", "A-0002", "A-0001"], status="rejected")
    ex.script(response("clean"))
    ex.start()
    w.deliver_next()
    assert w.order().review_reasons == []


def test_order_number_guard_looks_at_the_newest_twenty(ex: Ex) -> None:
    """21件目より古い形は手がかりにしない（新しい 20件が PO-9999 の形なら、古い A-1 は無関係）。"""
    w = ex.world
    customer = ex.customer()
    _history(ex, customer, [f"PO-{9000 + i}" for i in range(20)] + ["A-1"] * 5)
    ex.script(response("clean"))
    ex.start()
    w.deliver_next()
    assert w.order().review_reasons == []


def test_duplicate_order_number_flagged(ex: Ex) -> None:
    w = ex.world
    customer = ex.customer()
    receipt_no = ex.past(customer, "PO-1001", status="needs_review")  # 手がかりの数に関わらず
    ex.script(response("clean"))
    ex.start()
    w.deliver_next()
    order = w.order()
    assert order.status == "needs_review"
    assert order.review_reasons == [
        f"この取引先から同じ注文番号の注文（#{receipt_no}）がすでにあります。"
        "重複していないか確かめてください。"
    ]


def test_duplicate_order_number_ignores_width(ex: Ex) -> None:
    """過去の注文が全角の番号でも、半角で読み取った同じ番号は重複として拾う。"""
    w = ex.world
    receipt_no = ex.past(ex.customer(), "ＰＯ－１００１", status="needs_review")
    ex.script(response("clean"))
    ex.start()
    w.deliver_next()
    assert w.order().review_reasons == [
        f"この取引先から同じ注文番号の注文（#{receipt_no}）がすでにあります。"
        "重複していないか確かめてください。"
    ]


def test_duplicate_order_number_ignores_rejected_orders(ex: Ex) -> None:
    w = ex.world
    ex.past(ex.customer(), "PO-1001", status="rejected")
    ex.script(response("clean"))
    ex.start()
    w.deliver_next()
    assert w.order().review_reasons == []


def test_duplicate_order_number_ignores_other_customers(ex: Ex) -> None:
    w = ex.world
    ex.customer()
    with ex.db.begin() as c:
        other = c.execute(
            text(
                "INSERT INTO customers (tenant_id, code, name) VALUES (:t, 'C-2', '乙工業')"
                " RETURNING id"
            ),
            {"t": w.tenant_id},
        ).scalar_one()
    ex.past(other, "PO-1001")
    ex.script(response("clean"))
    ex.start()
    w.deliver_next()
    assert w.order().review_reasons == []


def test_price_column_guard(ex: Ex) -> None:
    w = ex.world
    _history(ex, ex.customer(), ["PO-0003", "PO-0002", "PO-0001"])  # すべて単価あり
    data = _clean_json()
    for line in data["lines"]:
        line["unit_price"] = {"value": None, "confidence": 0.0}
    ex.script(json.dumps(data))
    ex.start()
    w.deliver_next()
    order = w.order()
    assert (order.stage, order.status) == ("extraction", "needs_review")
    assert order.review_reasons == [
        "この取引先の注文書にはいつも単価がありますが、今回は読み取れませんでした。確かめてください。"
    ]


def test_price_column_guard_counts_confirmed_orders_without_an_order_number(ex: Ex) -> None:
    """注文番号が読めなかった確定の注文も、単価の手がかり（新しい20件）に数える。"""
    w = ex.world
    _history(ex, ex.customer(), [None, None, None])
    data = _clean_json()
    for line in data["lines"]:
        line["unit_price"] = {"value": None, "confidence": 0.0}
    ex.script(json.dumps(data))
    ex.start()
    w.deliver_next()
    assert len(w.order().review_reasons) == 1
    assert "いつも単価があります" in w.order().review_reasons[0]


def test_price_column_guard_is_quiet_for_a_customer_without_prices(ex: Ex) -> None:
    w = ex.world
    _history(ex, ex.customer(), ["PO-0003", "PO-0002", "PO-0001"], priced=False)
    data = _clean_json()
    for line in data["lines"]:
        line["unit_price"] = {"value": None, "confidence": 0.0}
    ex.script(json.dumps(data))
    ex.start()
    w.deliver_next()
    assert w.order().review_reasons == []


def test_guards_reasons_come_after_the_extraction_reasons(ex: Ex) -> None:
    w = ex.world
    _history(ex, ex.customer(), ["A-0003", "A-0002", "A-0001"])
    ex.script(response("clean").replace("0.97", "0.5"))
    ex.start()
    w.deliver_next()
    assert w.order().review_reasons == [
        "注文番号が読み取りにくいため、確かめてください。",
        FORM_REASON,
    ]


# ---- 読取の AI の答えの保存の上限 ----


def test_llm_output_capped(ex: Ex) -> None:
    """AI の答えが JSON で 64KB を超えたら、切り詰めて「切り詰めた」印を付ける（JSON のまま）。"""
    data = _clean_json()
    data["lines"][0]["raw_name"]["value"] = "ボ" * 40_000  # UTF-8 で 120KB
    ex.script(json.dumps(data))
    ex.start()
    assert ex.world.deliver_next() == "committed"
    llm = _extraction_output(ex)["llm"]
    assert llm["truncated"] is True
    assert len(json.dumps(llm, ensure_ascii=False).encode()) <= 64 * 1024
    assert llm["order_number"] == {"value": "PO-1001", "confidence": 0.97}  # 見出しは残る


def test_llm_output_under_the_cap_is_kept_whole(ex: Ex) -> None:
    ex.script(response("clean"))
    ex.start()
    ex.world.deliver_next()
    assert "truncated" not in _extraction_output(ex)["llm"]
