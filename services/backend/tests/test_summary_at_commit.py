"""段階の確定で出る要約は、その段階の `persist` が書いた取引先・明細を反映している。"""

from pathlib import Path

import pytest
from conftest import World
from sqlalchemy import Engine, text

from juhacchu.pipeline.build import build_handlers
from juhacchu.pipeline.extraction import ExtractionOutput
from juhacchu.pipeline.intake import IntakeOutput
from juhacchu.testing.fakes import ScriptedLlm

RESPONSES = Path(__file__).parent / "llm_responses"


@pytest.fixture
def scripted(world: World, operator_engine: Engine) -> ScriptedLlm:
    with operator_engine.begin() as c:
        c.execute(
            text("INSERT INTO customers (tenant_id, code, name) VALUES (:t, 'C001', :n)"),
            {"t": world.tenant_id, "n": "東和機械株式会社"},
        )
    llm = ScriptedLlm()
    llm.add(
        world.deps.settings.intake_model,
        IntakeOutput,
        (RESPONSES / "intake_order.json").read_text(),
    )
    llm.add(
        world.deps.settings.extraction_model,
        ExtractionOutput,
        (RESPONSES / "extraction_clean.json").read_text(),
    )
    world.deps.llm = llm
    world.deps.handlers = build_handlers(world.deps, llm)
    return llm


def test_summary_at_commit_reflects_persisted_customer_and_lines(
    world: World, scripted: ScriptedLlm
) -> None:
    key = (world.tenant_id, world.upload())

    assert world.deliver_next() == "committed"  # 受付
    world.sweep()
    summary = world.summaries.summaries[key]
    assert (summary.stage, summary.customerName, summary.lineCount) == (
        "extraction",
        "東和機械株式会社",
        0,
    )

    assert world.deliver_next() == "committed"  # 読取（100×25 と 200×8）
    world.sweep()
    summary = world.summaries.summaries[key]
    assert (summary.stage, summary.lineCount, summary.amount) == ("matching", 2, 100 * 25 + 200 * 8)
    assert summary.customerName == "東和機械株式会社"
