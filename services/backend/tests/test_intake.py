"""受付係（intake）: 書類の種類と取引先を判定し、注文以外・取引先不明・複数の注文で止める。"""

import io
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from conftest import World
from PIL import Image
from pydantic import BaseModel
from sqlalchemy import Engine, Row, text

from juhacchu.llm.port import EmbedResult, EmbedTask, LlmOutputError, LlmResult
from juhacchu.pipeline.build import build_handlers
from juhacchu.pipeline.intake import PROMPT_VERSION, IntakeOutput, fit_long_side
from juhacchu.pipeline.stages import LEASE_SECONDS, Stage
from juhacchu.testing.fakes import FixedClock, ScriptedLlm, SimulatedCrash

RESPONSES = Path(__file__).parent / "llm_responses"
UNKNOWN_CUSTOMER = "取引先を特定できませんでした。取引先を選んでください。"


def response(name: str) -> str:
    return (RESPONSES / f"{name}.json").read_text()


@dataclass
class Intake:
    world: World
    llm: ScriptedLlm
    customers: dict[str, UUID]
    db: Engine

    @property
    def model(self) -> str:
        return self.world.deps.settings.intake_model

    def script(self, *items: str | Exception) -> None:
        self.llm.add(self.model, IntakeOutput, *items)

    def runs(self) -> list[Row[Any]]:
        with self.db.connect() as c:
            return list(
                c.execute(
                    text(
                        "SELECT attempt, outcome, output, error, input, model, input_tokens,"
                        " output_tokens, duration_ms FROM stage_runs"
                        " WHERE order_id = :o AND stage = 'intake' ORDER BY attempt"
                    ),
                    {"o": self.world.order_id},
                ).all()
            )

    def task_stages(self) -> list[str]:
        """DB の outbox にある task の段階（作られた順）。"""
        with self.db.connect() as c:
            return list(
                c.execute(
                    text(
                        "SELECT stage FROM outbox WHERE order_id = :o AND kind = 'task'"
                        " ORDER BY created_at, id"
                    ),
                    {"o": self.world.order_id},
                ).scalars()
            )


@pytest.fixture
def intake(world: World, operator_engine: Engine) -> Intake:
    customers: dict[str, UUID] = {}
    with operator_engine.begin() as c:
        for code, name in (("C001", "東和機械株式会社"), ("C002", "北斗プレス工業株式会社")):
            customers[code] = c.execute(
                text(
                    "INSERT INTO customers (tenant_id, code, name) VALUES (:t, :c, :n) RETURNING id"
                ),
                {"t": world.tenant_id, "c": code, "n": name},
            ).scalar_one()
    llm = ScriptedLlm(input_tokens=1234, output_tokens=56)
    world.deps.llm = llm
    world.deps.handlers = build_handlers(world.deps, llm)
    return Intake(world, llm, customers, operator_engine)


class SlowLlm:
    """呼ばれるたびに時計を進めてから、ScriptedLlm に任せる（所要時間を測るため）。"""

    def __init__(self, inner: ScriptedLlm, clock: FixedClock, seconds: float) -> None:
        self.inner, self.clock, self.seconds = inner, clock, seconds

    def generate[T: BaseModel](
        self,
        *,
        model: str,
        prompt: str,
        images: Sequence[bytes],
        schema: type[T],
        timeout_seconds: float | None = None,
    ) -> LlmResult[T]:
        self.clock.advance(self.seconds)
        return self.inner.generate(
            model=model,
            prompt=prompt,
            images=images,
            schema=schema,
            timeout_seconds=timeout_seconds,
        )

    def embed(
        self,
        *,
        model: str,
        texts: Sequence[str],
        task: EmbedTask,
        timeout_seconds: float | None = None,
    ) -> EmbedResult:
        return self.inner.embed(
            model=model, texts=texts, task=task, timeout_seconds=timeout_seconds
        )


def test_intake_order_with_known_customer_advances(intake: Intake) -> None:
    w = intake.world
    w.deps.handlers = build_handlers(w.deps, SlowLlm(intake.llm, w.clock, 1.5))
    intake.script(response("intake_order"))
    w.upload()

    assert w.deliver_next() == "committed"

    order = w.order()
    assert (order.stage, order.status) == ("extraction", "queued")
    assert order.customer_id == intake.customers["C001"]
    assert order.review_reasons == []
    assert intake.task_stages() == ["intake", "extraction"]
    [run] = intake.runs()
    assert run.outcome == "committed"
    assert run.model == intake.model == "gemini-3.1-flash-lite"
    assert (run.input_tokens, run.output_tokens) == (1234, 56)
    assert run.duration_ms == 1500
    assert run.input["prompt_version"] == PROMPT_VERSION
    assert run.output == {
        "doc_type": "order",
        "customer_code": "C001",
        "raw_customer_code": "C001",
        "multiple_orders": False,
    }
    # 1ページ目の画像1枚と、取引先の一覧（code と name）がプロンプトに入る
    [call] = intake.llm.calls
    assert (call.model, call.schema) == (intake.model, IntakeOutput)
    # 引継ぎの期限（180秒）より30秒早く打ち切る
    assert call.timeout_seconds == LEASE_SECONDS[Stage.intake] - 30 == 150
    assert len(call.images) == 1
    assert Image.open(io.BytesIO(call.images[0])).format == "PNG"
    for needle in ("C001", "東和機械株式会社", "C002", "北斗プレス工業株式会社"):
        assert needle in call.prompt


def test_intake_sees_only_its_own_tenants_customers(
    intake: Intake, make_tenant: Callable[[str], UUID]
) -> None:
    """他社の取引先（同じ code「C001」・他社だけの「C777」）は、プロンプトにも選択肢にも出ない。"""
    other = make_tenant("other")
    with intake.db.begin() as c:
        for code, name in (("C001", "他社の同じ番号の会社"), ("C777", "他社だけの会社")):
            c.execute(
                text("INSERT INTO customers (tenant_id, code, name) VALUES (:t, :c, :n)"),
                {"t": other, "c": code, "n": name},
            )
    w = intake.world
    intake.script(
        response("intake_order"),
        '{"doc_type": "order", "customer_code": "C777", "multiple_orders": false}',
    )
    first = w.upload()
    second = w.upload(_big_png(800, 600))
    assert [w.deliver_next(), w.deliver_next()] == ["committed", "committed"]

    with intake.db.connect() as c:
        rows = {
            r.id: r
            for r in c.execute(
                text("SELECT id, customer_id, review_reasons FROM orders WHERE id IN (:a, :b)"),
                {"a": first, "b": second},
            )
        }
    assert rows[first].customer_id == intake.customers["C001"]  # 自社の C001
    assert rows[first].review_reasons == []
    assert rows[second].customer_id is None
    assert rows[second].review_reasons == [UNKNOWN_CUSTOMER]

    for call in intake.llm.calls:
        assert "他社" not in call.prompt
        assert "C777" not in call.prompt


def test_quote_request_stops_at_intake(intake: Intake) -> None:
    w = intake.world
    intake.script(response("intake_quote_request"))
    w.upload()

    assert w.deliver_next() == "committed"

    order = w.order()
    assert (order.stage, order.status) == ("intake", "needs_review")
    assert order.review_reasons == [
        "この書類は見積依頼のようです。注文として進めてよいか確かめてください。"
    ]
    assert order.ever_flagged is True
    # 止まっても、分かった取引先は書く
    assert order.customer_id == intake.customers["C001"]
    assert intake.task_stages() == ["intake"]
    assert w.queue.tasks_for_stage("extraction") == []


@pytest.mark.parametrize(
    ("doc_type", "label"),
    [("change", "変更の連絡"), ("cancel", "取消の連絡"), ("other", "注文書以外")],
)
def test_other_doc_types_stop_with_their_label(intake: Intake, doc_type: str, label: str) -> None:
    w = intake.world
    intake.script(
        f'{{"doc_type": "{doc_type}", "customer_code": "C002", "multiple_orders": false}}'
    )
    w.upload()
    w.deliver_next()
    order = w.order()
    assert order.status == "needs_review"
    assert order.review_reasons == [
        f"この書類は{label}のようです。注文として進めてよいか確かめてください。"
    ]


def test_unknown_customer_code_is_treated_as_unknown(intake: Intake) -> None:
    w = intake.world
    intake.script(response("intake_unknown_customer"))
    w.upload()

    assert w.deliver_next() == "committed"

    order = w.order()
    assert (order.stage, order.status) == ("intake", "needs_review")
    assert order.customer_id is None
    assert order.review_reasons == [UNKNOWN_CUSTOMER]
    [run] = intake.runs()
    assert run.output["customer_code"] is None
    assert run.output["raw_customer_code"] == "C999"


def test_null_customer_code_is_unknown(intake: Intake) -> None:
    w = intake.world
    intake.script('{"doc_type": "order", "customer_code": null, "multiple_orders": false}')
    w.upload()
    w.deliver_next()
    assert w.order().review_reasons == [UNKNOWN_CUSTOMER]


def test_multiple_orders_stop_with_every_reason(intake: Intake) -> None:
    w = intake.world
    intake.script(response("intake_multiple_orders"))
    w.upload()
    w.deliver_next()
    order = w.order()
    assert order.status == "needs_review"
    assert order.customer_id == intake.customers["C002"]
    assert order.review_reasons == [
        "1つの書類に複数の注文が入っているようです。分けずに進めてよいか確かめてください。"
    ]

    # 理由が重なれば、すべてを並べる
    intake.script('{"doc_type": "cancel", "customer_code": "X", "multiple_orders": true}')
    w.upload(_big_png(800, 600))
    w.deliver_next()
    assert w.order().review_reasons == [
        "この書類は取消の連絡のようです。注文として進めてよいか確かめてください。",
        UNKNOWN_CUSTOMER,
        "1つの書類に複数の注文が入っているようです。分けずに進めてよいか確かめてください。",
    ]


def test_intake_invalid_llm_output_retries_then_fails(intake: Intake) -> None:
    w = intake.world
    assert w.deps.settings.max_task_attempts == 5
    # 壊れた JSON・型に合わない JSON・空の応答・安全フィルタでの拒否
    intake.script(
        "{not json",
        '{"doc_type": "invoice", "customer_code": null, "multiple_orders": false}',
        "",
        LlmOutputError("blocked by safety filter"),
        LlmOutputError("empty response"),
    )
    w.upload()

    outcomes: list[str] = []
    for _ in range(5):
        w.clock.advance(1)
        outcomes.append(w.deliver_next())

    assert outcomes == ["retry", "retry", "retry", "retry", "failed"]
    order = w.order()
    assert (order.stage, order.status, order.lease_until) == ("intake", "failed", None)
    assert order.customer_id is None
    runs = intake.runs()
    assert [r.outcome for r in runs] == ["discarded"] * 4 + ["failed"]
    assert all(r.error.startswith("LlmOutputError: ") for r in runs)
    assert intake.task_stages() == ["intake"]
    assert not w.has_pending()


def test_intake_is_idempotent(intake: Intake) -> None:
    """書き込みの直後に落ちて、同じ intake がもう一度届いても、結果は1回分だけ。"""
    w = intake.world
    intake.script(response("intake_order"), response("intake_order"))
    w.upload()
    intake_task = w.queue.tasks_for_stage("intake")[0]

    with pytest.raises(SimulatedCrash):
        w.deliver_next(crash_at="after_commit")
    # Cloud Tasks が同じ intake を再配信する
    w.clock.advance(1)
    w.queue.tasks.append(intake_task)
    assert w.deliver_next() == "already_done"
    w.sweep()  # 送り残しの outbox（extraction の task）を送る

    order = w.order()
    assert order.customer_id == intake.customers["C001"]
    assert (order.stage, order.status) == ("extraction", "queued")
    assert intake.task_stages() == ["intake", "extraction"]
    # 見回りは他のテストの会社の行も送るので、この注文の分だけを数える
    own = str(w.order_id)
    assert [t.payload["order_id"] for t in w.queue.tasks_for_stage("extraction")].count(own) == 1
    assert [r.outcome for r in intake.runs()] == ["committed"]
    assert len(intake.llm.calls) == 1


def test_intake_sends_first_page_shrunk_to_2000px(intake: Intake) -> None:
    w = intake.world
    intake.script(response("intake_order"))
    w.upload(_big_png(3000, 2400))
    assert w.deliver_next() == "committed"
    [call] = intake.llm.calls
    assert Image.open(io.BytesIO(call.images[0])).size == (2000, 1600)


def _big_png(width: int, height: int) -> bytes:
    im = Image.new("RGB", (width, height), "white")
    for x in range(0, width, 50):
        im.putpixel((x, height // 2), (0, 0, 0))
    buf = io.BytesIO()
    im.save(buf, format="PNG")
    return buf.getvalue()


def test_fit_long_side_keeps_small_images_and_aspect() -> None:
    small = _big_png(800, 600)
    assert fit_long_side(small, 2000) == small
    tall = fit_long_side(_big_png(1000, 4000), 2000)
    assert Image.open(io.BytesIO(tall)).size == (500, 2000)


def test_build_handlers_replaces_intake_extraction_and_matching(intake: Intake) -> None:
    from juhacchu.pipeline.handlers import PASSTHROUGH_HANDLERS

    handlers = build_handlers(intake.world.deps, intake.llm)
    assert set(handlers) == set(PASSTHROUGH_HANDLERS)
    for stage in (Stage.intake, Stage.extraction, Stage.matching):
        assert handlers[stage] is not PASSTHROUGH_HANDLERS[stage]
    for stage in (Stage.allocation, Stage.reply):
        assert handlers[stage] is PASSTHROUGH_HANDLERS[stage]
