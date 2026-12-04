"""確認の基準の見直し（data/eval/tune.py）を、手で作った小さな記録と正解で確かめる。

パイプラインは流し直さない（記録した AI の答え・照合の候補の類似度から試算する）。DB も AI も
使わない。正解と結果の形は test_eval_score.py の手で作る道具を使う。
"""

import json
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from PIL import Image, ImageDraw
from test_eval_score import REPO, g_line, result, stage_run, t_line, truth

from juhacchu.pipeline import matching

sys.path.insert(0, str(REPO / "data" / "eval"))

import tune  # noqa: E402  (sys.path を足してから読む)

PRICES = {"P-1001": 12, "P-1003": 8, "P-2001": 480, "P-2009": 4500, "P-3001": 1250}
Low = Mapping[tuple[int | None, str], float]
LINE_FIELDS = ("raw_name", "raw_code", "quantity", "unit", "unit_price")


def raw_of(
    got: Sequence[dict[str, Any]], low: Low | None = None, order_number: str = "C001-X-001"
) -> dict[str, Any]:
    """読んだ明細 `got`（g_line）から AI の答え（extraction_raw）を作る。確信度は 0.99、
    `low` の（行・項目）だけその値（見出しは行 None）。"""

    def item(line: int | None, fld: str, value: object) -> dict[str, object]:
        return {"value": value, "confidence": (low or {}).get((line, fld), 0.99)}

    return {
        "order_number": item(None, "order_number", order_number),
        "requested_date": item(None, "requested_date", "2026-11-20"),
        "lines": [
            {"line_no": g["line_no"]} | {f: item(g["line_no"], f, g[f]) for f in LINE_FIELDS}
            for g in got
        ],
    }


def matching_run(*lines: tuple[str, Sequence[tuple[str, float]]]) -> dict[str, Any]:
    """照合の段階の記録（行ごとの決め方と、候補の品番と類似度）。"""
    run = stage_run("matching", "m-embed", (10, 0))
    run["output"] = {
        "lines": [
            {
                "line_no": n,
                "method": method,
                "product_id": None,
                "candidates": [
                    {"product_id": f"id-{c}", "code": c, "score": s} for c, s in candidates
                ],
            }
            for n, (method, candidates) in enumerate(lines, start=1)
        ],
        "embed_calls": 1,
    }
    return run


def recorded(
    t: dict[str, Any],
    got: list[dict[str, Any]],
    *,
    raw: dict[str, Any],
    match: dict[str, Any] | None,
    final: tuple[str, str],
    reasons: Sequence[str] = (),
) -> dict[str, Any]:
    runs = [stage_run("intake", "m-lite", (100, 10)), stage_run("extraction", "m-flash", (1, 1))]
    if match is not None:
        runs.append(match)
    return result(t, got, final=final, reasons=reasons, stage_runs=runs, raw=raw)


def small_run() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """5件の注文:

    単価の欄はどれも無い。ナットとベアリングは品番の欄が空（照合はベクトル検索）。

    - 0001: 2行目の照合の1位が誤り（0.82 対 0.80）。3行目は品名が読めず対応づかない（採点の外れ）
    - 0002: 1行目の照合の1位は正しいが、差 0.03 で決めきれない
    - 0003: 注文番号の確信度 0.9（値は正しい）
    - 0004: 印字の無い品番に確信度 0（値が無いので読取は止めない。品名で照合して決まる）
    - 0005: 1行目の数量の読み違い（確信度 0.9）
    - 0006: 誤りも低い確信度も無い
    """
    bolt, nut = (
        t_line(1, "P-1001", "六角ボルト M8x30", price=None),
        t_line(1, "P-1003", "六角ナット M8", price=None, printed=False),
    )
    bearing = t_line(2, "P-2001", "ベアリング 6204ZZ", price=None, printed=False)
    bracket = t_line(3, "P-3001", "アルミ固定ブラケット A型", price=None)
    truths: list[dict[str, Any]] = []
    results: list[dict[str, Any]] = []

    t = truth("order-0001.pdf", [bolt, bearing, bracket])
    got = [
        g_line(1, "六角ボルト M8x30", "P-1001", price=None, product="P-1001"),
        g_line(2, "ベアリング 6204ZZ", price=None, candidates=["P-2009", "P-2001"]),
        g_line(3, "XYZ", "P-3001", price=None, product="P-3001"),
    ]
    match = matching_run(
        ("code", [("P-1001", 1.0)]),
        ("undecided", [("P-2009", 0.82), ("P-2001", 0.80), ("P-3001", 0.5)]),
        ("vector", [("P-3001", 0.6), ("P-1001", 0.3)]),
    )
    truths.append(t)
    results.append(
        recorded(
            t,
            got,
            raw=raw_of(got),
            match=match,
            final=("matching", "needs_review"),
            reasons=[matching.undecided(2)],
        )
    )

    t = truth("order-0002.pdf", [nut, {**bolt, "line_no": 2}])
    got = [
        g_line(1, "六角ナット M8", price=None, candidates=["P-1003", "P-1001"]),
        g_line(2, "六角ボルト M8x30", "P-1001", price=None, product="P-1001"),
    ]
    match = matching_run(
        ("undecided", [("P-1003", 0.80), ("P-1001", 0.77)]), ("code", [("P-1001", 1.0)])
    )
    truths.append(t)
    results.append(
        recorded(
            t,
            got,
            raw=raw_of(got),
            match=match,
            final=("matching", "needs_review"),
            reasons=[matching.undecided(1)],
        )
    )

    t = truth("order-0003.pdf", [bolt])
    got = [g_line(1, "六角ボルト M8x30", "P-1001", price=None, product="P-1001")]
    truths.append(t)
    results.append(
        recorded(
            t,
            got,
            raw=raw_of(got, {(None, "order_number"): 0.9}),
            match=matching_run(("code", [("P-1001", 1.0)])),
            final=("done", "awaiting_approval"),
        )
    )

    t = truth("order-0004.pdf", [bolt, bearing])
    got = [
        g_line(1, "六角ボルト M8x30", "P-1001", price=None, product="P-1001"),
        g_line(2, "ベアリング 6204ZZ", None, price=None, product="P-2001"),
    ]
    truths.append(t)
    results.append(
        recorded(
            t,
            got,
            raw=raw_of(got, {(2, "raw_code"): 0.0}),
            match=matching_run(("code", [("P-1001", 1.0)]), ("name", [("P-2001", 1.0)])),
            final=("done", "awaiting_approval"),
        )
    )

    t = truth("order-0005.pdf", [bolt])
    got = [g_line(1, "六角ボルト M8x30", "P-1001", qty=11, price=None, product="P-1001")]
    truths.append(t)
    results.append(
        recorded(
            t,
            got,
            raw=raw_of(got, {(1, "quantity"): 0.9}),
            match=matching_run(("code", [("P-1001", 1.0)])),
            final=("done", "awaiting_approval"),
        )
    )

    t = truth("order-0006.pdf", [bolt])
    got = [g_line(1, "六角ボルト M8x30", "P-1001", price=None, product="P-1001")]
    truths.append(t)
    results.append(
        recorded(
            t,
            got,
            raw=raw_of(got),
            match=matching_run(("code", [("P-1001", 1.0)])),
            final=("done", "awaiting_approval"),
        )
    )
    return truths, results


CURRENT = tune.Criteria(confidence=0.85, similarity=0.5, margin=0.05)


def _tuning() -> tune.Tuning:
    truths, results = small_run()
    return tune.tune(
        truths,
        results,
        CURRENT,
        PRICES,
        confidence_grid=(0.8, 0.95, 1.0),
        similarity_grid=(0.8,),
        margin_grid=(0.02, 0.03),
    )


def _row(rows: Sequence[tune.Row], c: float, s: float, m: float) -> tune.Row:
    [row] = [r for r in rows if r.criteria == tune.Criteria(c, s, m)]
    return row


def test_tune_table_from_recorded_scores() -> None:
    t = _tuning()

    # 今の基準での試算は、記録の止まった段階と合う
    assert t.mismatches == []
    now = _row(t.confidence_rows, 0.85, 0.5, 0.05)
    assert (now.orders, now.stopped, now.unknown) == (6, 2, 0)
    assert now.stopped_by == {"matching": 2}
    # 0004: 印字の無い品番（値が無い）は、確信度 0 でも、どの基準でも指摘しない
    assert now.bug_only == 0
    # 読取の誤り: 0005 の数量（見逃し）。対応づけの外れ（0001 の3行目の品名・品番・数量・単位）は
    # 「すべて」にだけ入る
    assert now.errors[("extraction", "aligned")] == (0, 1)
    assert now.errors[("extraction", "all")] == (0, 5)
    # 照合の誤り: 0001 の2行目（決めきれずに知らせた）。3行目の品番は対応づけの外れ
    assert now.errors[("matching", "aligned")] == (1, 1)
    assert now.errors[("matching", "all")] == (1, 2)
    assert now.miss("extraction") == 1.0
    assert now.miss("matching") == 0.0
    assert now.miss("matching", "all") == 0.5

    strict = _row(t.confidence_rows, 0.95, 0.5, 0.05)
    assert strict.stopped == 4  # 0003・0005 も読取で止まる（0004 は止まらない）
    assert strict.errors[("extraction", "aligned")] == (1, 1)
    assert strict.errors[("matching", "aligned")] == (1, 1)  # 0001 は照合まで進んで知らせる

    # 差 0.03: 0002 は決まり（止まらない）、0001 の2行目（差 0.02）は決めずに知らせる
    loose = _row(t.matching_rows, 0.85, 0.5, 0.03)
    assert (loose.stopped, loose.errors[("matching", "aligned")]) == (1, (1, 1))
    # 差 0.02: 0001 の2行目も誤った品番に決まる（見逃し）
    looser = _row(t.matching_rows, 0.85, 0.5, 0.02)
    assert (looser.stopped, looser.errors[("matching", "aligned")]) == (0, (0, 1))
    assert _row(t.matching_rows, 0.85, 0.8, 0.03).stopped == 1

    # 1.0 はすべての注文を止める（見逃しは 0 でも、確かめる意味が無いので推奨しない）
    everything = _row(t.confidence_rows, 1.0, 0.5, 0.05)
    assert (everything.stopped, everything.orders) == (6, 6)
    assert everything.miss("extraction") == 0.0
    assert tune.pick([everything], "extraction", CURRENT) is None
    # 推奨: 見逃し率 5% 以下で、止まる注文がいちばん少ない値（同じなら今の値に近いほう）
    assert t.confidence_pick is not None and t.confidence_pick.criteria.confidence == 0.95
    assert t.matching_pick is not None
    assert t.matching_pick.criteria == tune.Criteria(0.85, 0.5, 0.03)
    assert t.joint.criteria == tune.Criteria(0.95, 0.5, 0.03)
    assert t.joint.stopped == 3  # 0001（照合）・0003・0005（読取）

    md = tune.render(t, run={"set": "v1", "label": "toy", "dir": "x"}, skew=None)
    assert "| 0.85（今の値） | 2/6（33.3%） |" in md
    assert "印字の無い項目への指摘だけ" in md


def test_price_check_runs_on_newly_decided_lines() -> None:
    """決めきれなかった行が、基準を緩めて決まると、単価の確かめも起きる（マスタの単価で）。"""
    t = truth("order-0001.pdf", [t_line(1, "P-1001", "六角ボルト M8x30", price=12)])
    got = [g_line(1, "六角ボルト M8x30", None, price=12, candidates=["P-2009", "P-1001"])]
    res = recorded(
        t,
        got,
        raw=raw_of(got),
        match=matching_run(("undecided", [("P-2009", 0.807), ("P-1001", 0.802)])),
        final=("matching", "needs_review"),
        reasons=[matching.undecided(1)],
    )
    tuning = tune.tune(
        [t], [res], CURRENT, PRICES, confidence_grid=(), similarity_grid=(), margin_grid=(0.0,)
    )
    row = _row(tuning.matching_rows, 0.85, 0.5, 0.0)
    # 1位（P-2009、4500円）に決まると単価が違うので止まるが、指摘は単価なので品番の誤りは見逃し
    assert row.stopped == 1
    assert row.errors[("matching", "aligned")] == (0, 1)


def test_locked_lines_get_the_price_check_like_the_pipeline() -> None:
    """人が選んだ品番（locked。候補は空）の行も、係と同じく、その品番のマスタの単価と比べる。"""
    t = truth("order-0001.pdf", [t_line(1, "P-1001", "六角ボルト M8x30", price=15)])
    got = [g_line(1, "六角ボルト M8x30", None, price=15, product="P-1001")]
    res = recorded(
        t,
        got,
        raw=raw_of(got),
        match=matching_run(("locked", [])),
        final=("matching", "needs_review"),
        reasons=[matching.price_differs(1, 12)],
    )
    tuning = tune.tune(
        [t], [res], CURRENT, PRICES, confidence_grid=(), similarity_grid=(), margin_grid=()
    )
    assert tuning.mismatches == []
    assert _row(tuning.matching_rows, 0.85, 0.5, 0.05).stopped_by == {"matching": 1}


def test_criteria_of_a_run_reads_the_recorded_margin() -> None:
    """基準線の回の run.json には差の下限が無い。照合の記録（stage_runs.input）から読む。"""
    run = {"review_criteria": {"extraction_confidence_min": 0.85, "match_similarity_min": 0.5}}
    match = stage_run("matching", "m-embed", (1, 0))
    match["input"] = {"match_margin_min": 0.04}
    res = {"stage_runs": [match]}
    assert tune.criteria_of(run, [res]) == tune.Criteria(0.85, 0.5, 0.04)


def _text_page(skew: float) -> Image.Image:
    """文字の行に見える黒い帯の並んだページ（評価の組と同じく PIL の rotate で傾ける）。"""
    page = Image.new("L", (850, 1100), 255)
    draw = ImageDraw.Draw(page)
    for row in range(14):
        y = 120 + row * 60
        for x in range(80, 760, 140):
            draw.rectangle((x, y, x + 110, y + 18), fill=0)
    return page.rotate(skew, resample=Image.Resampling.BICUBIC, fillcolor=255) if skew else page


def test_skew_table_from_truth(tmp_path: Path) -> None:
    files = tmp_path / "v1" / "files"
    files.mkdir(parents=True)
    for name, skew in (("order-0001", 3.0), ("order-0002", -2.0), ("order-0003", 0.0)):
        _text_page(skew).save(files / f"{name}.pdf", "PDF", resolution=100)
        (files / f"{name}.json").write_text(
            json.dumps({"file": f"{name}.pdf", "skew_deg": skew}), encoding="utf-8"
        )

    samples = tune.skew_samples(tmp_path / "v1")

    by_file = {s.file: s for s in samples}
    assert [s.file for s in samples] == ["order-0001.pdf", "order-0002.pdf", "order-0003.pdf"]
    # 正解は PIL の rotate の角度（正は反時計回り）。推定は直す角度（cv2 の向き）なので符号が逆
    assert by_file["order-0001.pdf"].needed == -3.0
    assert by_file["order-0001.pdf"].angle == pytest.approx(-3.0, abs=0.3)
    assert by_file["order-0002.pdf"].angle == pytest.approx(2.0, abs=0.3)
    rows = tune.skew_table(samples, margins=(1.3, 1e9))
    current, never = rows
    assert (current.margin, current.counts["ok"]) == (1.3, 3)
    # 倍率を大きくしすぎると直さない: 傾いた2枚は「傾いたまま」
    assert never.counts["untouched"] == 2
    assert never.counts["ok"] == 1
    assert tune.skew_class(needed=-3.0, applied=-3.4) == "ok"  # 0.5° 未満の差は合う
    assert tune.skew_class(needed=-3.0, applied=-4.0) == "over"
    assert tune.skew_class(needed=-3.0, applied=-2.0) == "under"
    assert tune.skew_class(needed=-3.0, applied=2.0) == "wrong_way"
    assert tune.skew_class(needed=0.3, applied=0.0) == "ok"


def test_rewriting_the_report_keeps_the_hand_written_section(tmp_path: Path) -> None:
    out = tmp_path / "2026-12-04-tuning.md"
    tune.write_report(out, "# 表 1\n")
    text = out.read_text(encoding="utf-8")
    assert text.startswith("# 表 1\n")
    assert tune.HAND_MARK in text
    out.write_text(text + "\n決めたこと: 差は 0.03\n", encoding="utf-8")

    tune.write_report(out, "# 表 2\n")

    again = out.read_text(encoding="utf-8")
    assert again.startswith("# 表 2\n")
    assert "# 表 1" not in again
    assert again.endswith("決めたこと: 差は 0.03\n")
