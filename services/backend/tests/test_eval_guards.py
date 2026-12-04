"""守りの試算（data/eval/guards.py）を、手で作った小さな記録と正解で確かめる。

パイプラインも DB も AI も使わない（記録した AI の答えに、guards.py の関数を当てるだけ）。
"""

import hashlib
import sys
from typing import Any

from test_eval_score import REPO, t_line, truth

sys.path.insert(0, str(REPO / "data" / "eval"))

import guards as sim  # noqa: E402  (sys.path を足してから読む)
import run_eval  # noqa: E402


def raw(number: str | None, price: int | None = 100, *, truncated: bool = False) -> dict[str, Any]:
    def item(v: object) -> dict[str, object]:
        return {"value": v, "confidence": 0.99}

    out: dict[str, Any] = {
        "order_number": item(number),
        "requested_date": item("2026-11-20"),
        "lines": [
            {
                "line_no": 1,
                "raw_name": item("ボルト"),
                "raw_code": item(None),
                "quantity": item(1),
                "unit": item("個"),
                "unit_price": item(price),
            }
        ],
    }
    if truncated:
        out["truncated"] = True
    return out


def order(n: int, number: str, *, customer: str = "C001", price: int | None = 100) -> Any:
    t = truth(
        f"order-{n:04d}.pdf",
        [t_line(1, "P-1", "ボルト", price=price)],
        customer=customer,
        order_number=number,
    )
    t["issue_date"] = f"2026-11-{n:02d}"
    return t


def result_of(t: dict[str, Any], raw_answer: dict[str, Any] | None) -> dict[str, Any]:
    return {"file": t["file"], "extraction_raw": raw_answer}


def test_guard_simulation_counts_false_alarms_and_catches() -> None:
    truths = [
        order(1, "C001-001"),
        order(2, "C001-002"),
        order(3, "C001-003"),
        order(4, "C001-004"),
        order(5, "C001-005"),
        order(6, "C001-006"),
        order(7, "C001-007"),
    ]
    reads = {
        1: raw("C001-001"),  # 正しい・止めない
        2: raw("C001-001"),  # 誤り（order-1 の番号と同じ）・重複で止める → 捕まえた
        3: raw("C001-0O3"),  # 誤り・形は同じ（9→A の1字違い: 形が変わる）→ 捕まえた
        4: raw("C001004"),  # 誤り・形が違う → 捕まえた
        5: raw("C001-005"),  # 正しい・止めない
        6: raw("C001-006", price=None),  # 番号は正しい・単価の読み落とし → 単価の守りで捕まえた
        7: raw("C001-1007"),  # 誤り・形が同じ桁違い → 形が違うので捕まえる
    }
    results = [result_of(t, reads[n]) for n, t in enumerate(truths, start=1)]
    sim_result = sim.simulate(truths, results)
    o = sim_result.order_number
    assert o.skipped_truncated == 0 and o.skipped_unread == 0
    assert o.correct == 3 and o.misread == 4
    assert o.false_alarms == 0
    assert o.caught == 4
    assert o.missed == 0
    assert sim_result.price.false_alarms == 0
    assert sim_result.price.caught == 1


def test_guard_simulation_counts_a_false_alarm_for_a_correct_but_odd_number() -> None:
    # 正解の番号の形が、ほかの注文の形と違う（取引先の中でも形がばらつくとき）→ 誤報
    truths = [order(1, "A-1"), order(2, "A-2"), order(3, "A-3"), order(4, "X9")]
    results = [result_of(t, raw(t["order_number"])) for t in truths]
    r = sim.simulate(truths, results).order_number
    assert r.false_alarms == 1
    assert r.false_alarm_files == ["order-0004.pdf"]


def test_guard_simulation_skips_truncated_and_unread() -> None:
    truths = [order(n, f"C001-{n:03d}") for n in range(1, 5)]
    results = [
        result_of(truths[0], raw("C001-001")),
        result_of(truths[1], raw("zzz", truncated=True)),
        result_of(truths[2], None),
        {"file": "order-0004.pdf"},  # 結果なし
    ]
    r = sim.simulate(truths, results)
    assert r.order_number.skipped_truncated == 1
    assert r.order_number.skipped_unread == 2
    assert r.order_number.correct + r.order_number.misread == 1


def test_threshold_table_does_not_touch_production_constants() -> None:
    from juhacchu.pipeline import guards

    before = (guards.MIN_HISTORY, guards.MAX_SHAPES)
    truths = [order(n, f"C001-{n:03d}") for n in range(1, 4)]
    results = [result_of(t, raw(t["order_number"])) for t in truths]
    rows = sim.threshold_table(truths, results, min_histories=(2, 3), max_shapes=(1, 2))
    assert {(r.min_history, r.max_shapes) for r in rows} == {(2, 1), (2, 2), (3, 1), (3, 2)}
    assert before == (guards.MIN_HISTORY, guards.MAX_SHAPES)


def test_run_json_records_inventory_hashes() -> None:
    hashes = run_eval.sample_hashes()
    for name in ("inventory.csv", "inbound.csv"):
        data = (REPO / "data" / "samples" / name).read_bytes()
        assert hashes[name] == hashlib.sha256(data).hexdigest()
