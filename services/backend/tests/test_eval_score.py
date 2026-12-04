"""採点と報告（data/eval/score.py）を、手で作った小さな正解と結果で確かめる。

スクリプトはパッケージの外（data/eval/）にあるので、`data/eval` を sys.path に足して読む。
DB も AI も使わない（結果は run_eval.py が書く results.jsonl と同じ形の dict）。
"""

import ast
import hashlib
import json
import sys
from collections import Counter
from collections.abc import Sequence
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from juhacchu.pipeline import allocation, extraction, intake, matching

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "data" / "eval"))

import score  # noqa: E402  (sys.path を足してから読む)

MODELS = {
    "intake": "m-lite",
    "extraction": "m-flash",
    "reply": "m-lite",
    "embedding": "m-embed",
}
ALL_STAGES = ("intake", "extraction", "matching", "allocation", "reply")


# ---- 手で作る正解と結果 ----


def t_line(
    n: int,
    code: str,
    name: str,
    qty: int = 10,
    unit: str = "個",
    price: int | None = 100,
    printed: bool = True,
) -> dict[str, Any]:
    return {
        "line_no": n,
        "product_code": code,
        "raw_name": name,
        "quantity": qty,
        "unit": unit,
        "unit_price": price,
        "code_printed": printed,
    }


def truth(
    file: str = "order-0001.pdf",
    lines: Sequence[dict[str, Any]] = (),
    *,
    customer: str = "C001",
    order_number: str = "C001-X-001",
    requested: str = "2026-11-20",
    variations: Sequence[str] = (),
    template: str = "grid",
) -> dict[str, Any]:
    return {
        "file": file,
        "customer_code": customer,
        "order_number": order_number,
        "issue_date": "2026-11-06",
        "requested_date": requested,
        "lines": list(lines),
        "variations": [f"template:{template}", "skew:+0.5", *variations],
        "template": template,
        "skew_deg": 0.5,
    }


def g_line(
    n: int,
    name: str,
    code: str | None = None,
    qty: int | None = 10,
    unit: str | None = "個",
    price: int | None = 100,
    *,
    product: str | None = None,
    candidates: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "line_no": n,
        "raw_name": name,
        "raw_code": code,
        "quantity": qty,
        "unit": unit,
        "unit_price": price,
        "confidence": {},
        "product": {"id": f"id-{product}", "code": product} if product else None,
        "match_candidates": [
            {"product_id": f"id-{c}", "code": c, "name": c, "score": 0.9 - i / 10}
            for i, c in enumerate(candidates)
        ],
        "allocation_outcome": None,
        "reply_date": None,
    }


def from_truth(t: dict[str, Any]) -> list[dict[str, Any]]:
    """正解どおりに読めて、照合も正しく決まった明細。"""
    return [
        g_line(
            ln["line_no"],
            ln["raw_name"],
            ln["product_code"] if ln["code_printed"] else None,
            ln["quantity"],
            ln["unit"],
            ln["unit_price"],
            product=ln["product_code"],
        )
        for ln in t["lines"]
    ]


def stage_run(
    stage: str,
    model: str | None = None,
    tokens: tuple[int | None, int | None] = (None, None),
    outcome: str | None = "committed",
    duration_ms: int = 100,
    error_class: str | None = None,
) -> dict[str, Any]:
    return {
        "stage": stage,
        "attempt": 1,
        "outcome": outcome,
        "model": model,
        "input_tokens": tokens[0],
        "output_tokens": tokens[1],
        "duration_ms": duration_ms,
        "input": None,
        "output": None,
        "error_class": error_class,
    }


def result(
    t: dict[str, Any],
    lines: Sequence[dict[str, Any]] | None = None,
    *,
    final: tuple[str, str] = ("done", "awaiting_approval"),
    reasons: Sequence[str] = (),
    stages: Sequence[str] = ALL_STAGES,
    header: dict[str, Any] | None = None,
    incomplete: bool = False,
    failure: dict[str, Any] | None = None,
    elapsed_ms: int = 1000,
    stage_runs: Sequence[dict[str, Any]] | None = None,
    raw: dict[str, Any] | None = None,
) -> dict[str, Any]:
    head: dict[str, Any] = {
        "customer_code": t["customer_code"],
        "order_number": t["order_number"],
        "requested_date": t["requested_date"],
        "header_confidence": {},
    }
    head.update(header or {})
    return {
        "file": t["file"],
        "receipt_no": 1,
        "order_id": "o-" + t["file"],
        "received_at": "2026-11-06T00:00:00+00:00",
        "status_path": [],
        "final": {"stage": final[0], "status": final[1]},
        "review_reasons": list(reasons),
        "incomplete": incomplete,
        "failure": failure,
        "header": head,
        "lines": list(from_truth(t) if lines is None else lines),
        "extraction_output": None,
        "extraction_raw": raw,
        "stage_runs": list(stage_runs if stage_runs is not None else map(stage_run, stages)),
        "ingested_at": "2026-12-04T00:00:00+00:00",
        "stopped_at": "2026-12-04T00:00:01+00:00",
        "elapsed_ms": elapsed_ms,
    }


def run_json(**extra: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "set": "v1",
        "label": "test",
        "llm": "vertex",
        "models": MODELS,
        "prompt_versions": {},
        "review_criteria": {},
        "git": {"commit": "abc", "dirty": False},
        "workers": 1,
        "master_embedding": {"model": "m-embed", "input_tokens": 0, "calls": 1},
        "started_at": "2026-12-04T01:00:00+00:00",
        "counts": {"orders": 0, "incomplete": 0},
    }
    base.update(extra)
    return base


def run_score(
    truths: Sequence[dict[str, Any]],
    results: Sequence[dict[str, Any]],
    prices: dict[str, Any] | None = None,
    **run_extra: Any,
) -> dict[str, Any]:
    return score.score(list(truths), list(results), run_json(**run_extra), prices or {})


LINES2 = [t_line(1, "P-1001", "六角ボルト M8x30"), t_line(2, "P-2001", "ベアリング 6204ZZ")]


# ---- 抽出 ----


def test_header_and_line_fields_scored() -> None:
    t = truth(lines=LINES2)
    got = from_truth(t)
    got[0]["raw_name"] = "六角ボルト　Ｍ８ｘ３０"  # 全角は NFKC で同じ
    got[1]["quantity"] = 11
    r = result(t, got, header={"order_number": "Ｃ001-X-001", "requested_date": "2026-11-21"})
    report = run_score([t], [r])
    ext = report["extraction"]
    assert (ext["correct"], ext["total"]) == (11, 13)  # 見出し3 + 明細2行 × 5
    assert ext["by_field"]["requested_date"] == {"correct": 0, "total": 1}
    assert ext["by_field"]["order_number"] == {"correct": 1, "total": 1}
    assert ext["by_field"]["raw_name"] == {"correct": 2, "total": 2}
    assert ext["by_field"]["quantity"] == {"correct": 1, "total": 2}
    assert ext["by_field"]["customer_code"] == {"correct": 1, "total": 1}


def test_uncoded_lines_excluded_from_extraction_code_score() -> None:
    t = truth(
        lines=[
            t_line(1, "P-1001", "六角ボルト M8x30", price=None),
            t_line(2, "P-2001", "ベアリング 6204ZZ", price=None, printed=False),
        ],
        variations=["no_price_column", "empty_code"],
    )
    got = from_truth(t)
    got[1]["raw_code"] = None  # 紙に無いので読めなくて正しい
    report = run_score([t], [result(t, got)])
    ext = report["extraction"]
    # 見出し3 + 1行目4（単価なし）+ 2行目3（品番・単価なし）
    assert ext["total"] == 10
    assert ext["correct"] == 10
    assert ext["by_field"]["raw_code"] == {"correct": 1, "total": 1}
    assert ext["not_printed"] == {"raw_code": 1, "unit_price": 2}
    # 照合は印字の無い行も採点する
    assert report["matching"]["top1"] == {"correct": 2, "total": 2}
    assert report["matching"]["by_code_printed"]["printed"]["top1"] == {"correct": 1, "total": 1}
    assert report["matching"]["by_code_printed"]["not_printed"]["top1"] == {
        "correct": 1,
        "total": 1,
    }


def test_line_alignment_survives_a_missing_line() -> None:
    t = truth(
        lines=[
            t_line(1, "P-1001", "六角ボルト M8x30"),
            t_line(2, "P-1007", "六角ボルト M8x35", qty=20),
            t_line(3, "P-2001", "ベアリング 6204ZZ"),
            t_line(4, "P-3001", "アルミ固定ブラケット A型"),
        ]
    )
    got = from_truth(t)
    del got[1]  # 2行目を読み飛ばした
    for n, ln in enumerate(got, start=1):
        ln["line_no"] = n  # 読取は詰めて番号を振り直す
    report = run_score([t], [result(t, got)])
    ext = report["extraction"]
    assert (ext["correct"], ext["total"]) == (3 + 15, 3 + 20)
    assert ext["unaligned_truth_lines"] == 1
    assert ext["extra_lines"] == 0
    assert report["matching"]["top1"] == {"correct": 3, "total": 4}


def test_alignment_follows_names_not_positions() -> None:
    """似た品名（M8x30・M8x35）でも、順を保って一番似た行に対応づける。"""
    truth_names = ["六角ボルト M8x30", "六角ボルト M8x35", "ベアリング 6204ZZ"]
    assert score.align(truth_names, ["六角ボルト M8x35", "ベアリング 6204ZZ"]) == [(1, 0), (2, 1)]
    assert score.align(truth_names, truth_names) == [(0, 0), (1, 1), (2, 2)]
    # 類似度が下限（ALIGN_MIN_SIMILARITY）に届かない行は対応づけない
    assert score.align(["六角ボルト M8x30"], ["アルミ固定ブラケット A型"]) == []
    assert score.similarity("六角ボルト M8x30", "六角ボルト M8x30") == 1.0
    assert score.similarity("", "六角ボルト") == 0.0
    # 品名が空で返った行は、必ず読み落とし＋余分な行になる
    assert score.align(["六角ボルト M8x30"], [""]) == []


def test_extra_lines_counted_separately() -> None:
    t = truth(lines=LINES2)
    got = from_truth(t)
    got.insert(1, g_line(2, "送料", qty=1, price=500))
    for n, ln in enumerate(got, start=1):
        ln["line_no"] = n
    report = run_score([t], [result(t, got)])
    ext = report["extraction"]
    assert ext["extra_lines"] == 1
    assert (ext["correct"], ext["total"]) == (13, 13)
    # 余分な行があると無修正の承認にはならない
    assert report["no_touch"] == {"correct": 0, "total": 1}


def test_text_normalization_rules() -> None:
    same = score.same
    assert same("raw_name", "六角ボルト M8x30", " 六角ボルト　Ｍ８ｘ３０ ")  # NFKC・空白
    assert same("raw_name", "六角ボルト  M8x30", "六角ボルト M8x30")  # 中の空白は1つに
    assert same("raw_name", "M8-30", "M8‐30")  # ハイフンの仲間は同じ
    assert same("raw_name", "m8x30", "M8X30")  # 英字の大小は同じ
    assert not same("raw_name", "ワッシャー", "ワッシャ-")  # 長音は品名ではハイフンにしない
    assert same("raw_name", "M8x30", "M8×30")  # × は X とみなす（S6）
    assert same("raw_name", "m8×30", "M8X30")
    assert score.similarity("六角ボルト M8×30", "六角ボルト M8x30") == 1.0
    assert not same("raw_name", "六角ボルト", "")
    assert same("raw_code", "P-1001", " p‐1001")  # 品番は normalize_code（空白も除く）
    assert same("raw_code", "P-1001", "P ー 1001")
    assert same("order_number", "C001/8BF799/001", "C001 / 8BF799 / 001")
    assert same("unit", "個", " 個 ")
    assert same("quantity", 10, 10) and not same("quantity", 10, 100)
    assert not same("quantity", 10, None)
    assert same("requested_date", "2026-11-20", "2026-11-20")
    assert not same("requested_date", "2026-11-20", "2027-11-20")
    assert not same("requested_date", "2026-11-20", None)


# ---- 照合 ----


def test_top1_and_top3_matching() -> None:
    lines = [
        t_line(1, "P-1001", "六角ボルト M8x30"),
        t_line(2, "P-1007", "六角ボルト M8x35"),
        t_line(3, "P-2001", "ベアリング 6204ZZ"),
        t_line(4, "P-2002", "ベアリング 6205ZZ"),
    ]
    t = truth(lines=lines)
    got = from_truth(t)
    got[0]["product"] = {"id": "x", "code": "P-1001"}  # 決めた・正しい
    got[1]["product"] = None  # 決めない・候補の2位が正しい
    got[1]["match_candidates"] = [
        {"product_id": "a", "code": "P-1001", "name": "", "score": 0.8},
        {"product_id": "b", "code": "P-1007", "name": "", "score": 0.79},
    ]
    got[2]["product"] = {"id": "y", "code": "P-2002"}  # 決めた・誤り、候補にも無い
    got[2]["match_candidates"] = [{"product_id": "y", "code": "P-2002", "name": "", "score": 1.0}]
    got[3]["product"] = None  # 決めない・候補の1位が正しい（上位1件は候補の1位）
    got[3]["match_candidates"] = [
        {"product_id": "z", "code": "P-2002", "name": "", "score": 0.7},
    ]
    report = run_score([t], [result(t, got)])
    assert report["matching"]["top1"] == {"correct": 2, "total": 4}
    assert report["matching"]["top3"] == {"correct": 3, "total": 4}


def _stopped_at_extraction(t: dict[str, Any]) -> dict[str, Any]:
    r = result(
        t,
        final=("extraction", "needs_review"),
        reasons=["1行目の単位が読み取りにくいため、確かめてください。"],
        stages=("intake", "extraction"),
    )
    for ln in r["lines"]:
        ln["product"], ln["match_candidates"] = None, []
    return r


def test_matching_target_leaves_out_orders_stopped_before_matching() -> None:
    """S5: 照合の前に止めた注文の行は、目標の分母に入れない（通しの値は別に出す）。"""
    t = truth(lines=LINES2)
    report = run_score([t], [_stopped_at_extraction(t)])
    matching = report["matching"]
    assert matching["top1"] == {"correct": 0, "total": 0}
    assert matching["top3"] == {"correct": 0, "total": 0}
    assert matching["all"]["top3"] == {"correct": 0, "total": 2}
    assert matching["excluded"] == {"orders": 1, "lines": 2}


def test_matching_target_denominator_mixes_failed_stopped_and_matched() -> None:
    """S5: 分母 = 照合が確定した注文の行 + 失敗・打ち切り・結果なしの注文のすべての行。"""
    matched = truth("order-0001.pdf", LINES2)
    stopped = truth("order-0002.pdf", [*LINES2, t_line(3, "P-3001", "アルミ固定ブラケット A型")])
    failed = truth("order-0003.pdf", LINES2)
    stuck = truth("order-0004.pdf", LINES2)
    lost = truth("order-0005.pdf", [t_line(1, "P-1001", "六角ボルト M8x30")])
    results = [
        result(matched),
        _stopped_at_extraction(stopped),
        result(
            failed,
            final=("extraction", "failed"),
            stages=("intake",),
            failure={"stage": "extraction", "attempt": 5, "error_class": "LlmOutputError"},
        ),
        result(
            stuck, final=("matching", "queued"), stages=("intake", "extraction"), incomplete=True
        ),
    ]
    report = run_score([matched, stopped, failed, stuck, lost], results)
    matching = report["matching"]
    assert matching["top1"] == {"correct": 2, "total": 2 + 2 + 2 + 1}
    assert matching["top3"] == {"correct": 2, "total": 7}
    assert matching["all"]["top1"] == {"correct": 2, "total": 2 + 3 + 2 + 2 + 1}
    assert matching["excluded"] == {"orders": 1, "lines": 3}
    target = report["targets"][1]
    assert (target["correct"], target["total"]) == (2, 7)
    assert target["all"] == {"correct": 2, "total": 10}


def test_extraction_target_leaves_out_orders_stopped_at_intake() -> None:
    """S7: 分母 = 読取が確定した注文 + 失敗・打ち切り・結果なしの注文（受付で止めた注文は除く）。"""
    read = truth("order-0001.pdf", LINES2)
    unknown = truth("order-0002.pdf", LINES2)
    failed = truth("order-0003.pdf", LINES2)
    lost = truth("order-0004.pdf", LINES2)
    empty_head = {"customer_code": None, "order_number": None, "requested_date": None}
    results = [
        result(read),
        result(
            unknown,
            [],
            final=("intake", "needs_review"),
            stages=("intake",),
            header=empty_head,
            reasons=[intake.UNKNOWN_CUSTOMER],
        ),
        result(
            failed,
            [],
            final=("intake", "failed"),
            stages=(),
            header=empty_head,
            failure={"stage": "intake", "attempt": 5, "error_class": "LlmOutputError"},
        ),
    ]
    report = run_score([read, unknown, failed, lost], results)
    ext = report["extraction"]
    assert (ext["correct"], ext["total"]) == (13, 13 * 3)
    assert ext["all"] == {"correct": 13, "total": 13 * 4}
    assert ext["excluded_orders"] == 1
    target = report["targets"][0]
    assert (target["correct"], target["total"]) == (13, 39)
    assert target["all"] == {"correct": 13, "total": 52}
    md = score.render(report)
    assert "通し（取り込みから、すべての注文）" in md


# ---- 失敗・途中 ----


def test_failed_orders_count_against_accuracy() -> None:
    ok = truth("order-0001.pdf", LINES2)
    failed = truth("order-0002.pdf", LINES2)
    stuck = truth("order-0003.pdf", LINES2)
    lost = truth("order-0004.pdf", LINES2)
    results = [
        result(ok),
        # 照合の後で失敗。読めた値は正しくても、失敗した注文の項目は誤りとして数える
        result(
            failed,
            final=("allocation", "failed"),
            stages=("intake", "extraction", "matching"),
            failure={"stage": "allocation", "attempt": 5, "error_class": "OperationalError"},
        ),
        result(stuck, final=("matching", "queued"), incomplete=True),
        # order-0004 は結果が無い（流れなかった）
    ]
    report = run_score([ok, failed, stuck, lost], results)
    ext = report["extraction"]
    assert (ext["correct"], ext["total"]) == (13, 4 * 13)
    assert report["matching"]["top1"] == {"correct": 2, "total": 8}
    flow = report["flow"]
    assert flow["orders"] == 4
    assert flow["reached"] == {"correct": 1, "total": 4}
    assert flow["failed"] == [
        {"file": "order-0002.pdf", "stage": "allocation", "error_class": "OperationalError"}
    ]
    assert [o["file"] for o in flow["incomplete"]] == ["order-0003.pdf"]
    assert flow["missing"] == ["order-0004.pdf"]
    assert report["no_touch"] == {"correct": 1, "total": 4}


def test_no_touch_needs_every_field_and_product_right() -> None:
    a = truth("order-0001.pdf", LINES2)
    b = truth("order-0002.pdf", LINES2)
    c = truth("order-0003.pdf", LINES2)
    got_b = from_truth(b)
    got_b[1]["unit"] = "箱"
    got_c = from_truth(c)
    got_c[0]["product"] = {"id": "q", "code": "P-9999"}
    report = run_score([a, b, c], [result(a), result(b, got_b), result(c, got_c)])
    assert report["no_touch"] == {"correct": 1, "total": 3}


# ---- 確認の基準の当たり具合 ----


def test_flag_recall_and_precision() -> None:
    one = truth("order-0001.pdf", LINES2)
    got1 = from_truth(one)
    got1[1]["quantity"] = 99  # 誤り・知らされた
    got1[0]["unit"] = "箱"  # 誤り・知らされなかった
    got1.append(g_line(3, "送料", qty=1))  # 余分な行・知らされた
    r1 = result(
        one,
        got1,
        final=("extraction", "needs_review"),
        stages=("intake", "extraction"),
        reasons=[
            "2行目の数量が読み取りにくいため、確かめてください。",  # 当たり
            "希望納期が読み取りにくいため、確かめてください。",  # 外れ（希望納期は正しい）
            "3行目の品名が読み取りにくいため、確かめてください。",  # 当たり（余分な行）
        ],
    )
    two = truth("order-0002.pdf", LINES2)
    r2 = result(
        two,
        final=("allocation", "needs_review"),
        stages=("intake", "extraction", "matching", "allocation"),
        header={"customer_code": "C002"},  # 誤り・知らされなかった
        reasons=[
            allocation.shortage(1, "六角ボルト M8x30", 10, 3),  # 業務の止まり（数えない）
            "見たことのない理由",
        ],
    )
    report = run_score([one, two], [r1, r2])
    flags = report["flags"]
    assert flags["recall"] == {"correct": 1, "total": 3}
    assert flags["precision"] == {"correct": 2, "total": 3}
    assert flags["by_field"]["quantity"] == {"errors": 1, "notified": 1}
    assert flags["by_field"]["unit"] == {"errors": 1, "notified": 0}
    assert flags["by_field"]["customer_code"] == {"errors": 1, "notified": 0}
    assert flags["by_reason"]["読取: 明細の確信度が低い"] == {"flags": 2, "hits": 2}
    assert flags["by_reason"]["読取: 見出しの確信度が低い"] == {"flags": 1, "hits": 0}
    assert flags["business"] == {"在庫: 在庫が足りない": 1}
    assert flags["unmapped"] == ["見たことのない理由"]
    # 1件目は照合まで進まなかったので、品番（照合）の誤りは当たり具合の外
    assert flags["unreached_errors"] == 2


def test_flags_on_fields_not_printed_are_counted_apart() -> None:
    t = truth(lines=[t_line(1, "P-1001", "六角ボルト M8x30", printed=False)])
    r = result(
        t,
        final=("extraction", "needs_review"),
        stages=("intake", "extraction"),
        reasons=["1行目の品番が読み取りにくいため、確かめてください。"],
    )
    flags = run_score([t], [r])["flags"]
    assert flags["precision"] == {"correct": 0, "total": 0}
    assert flags["not_printed_flags"] == 1


def test_values_produced_for_fields_not_on_paper_are_counted_apart() -> None:
    t = truth(
        lines=[
            t_line(1, "P-1001", "六角ボルト M8x30", price=None),
            t_line(2, "P-2001", "ベアリング 6204ZZ", price=None, printed=False),
        ],
        variations=["no_price_column", "empty_code"],
    )
    got = from_truth(t)
    got[0]["unit_price"] = 12  # 単価の欄が無いのに単価を出した
    got[1]["raw_code"] = "P-2001"  # 品番の欄が空なのに品番を出した
    r = result(
        t,
        got,
        final=("matching", "needs_review"),
        stages=("intake", "extraction", "matching"),
        reasons=[matching.price_differs(1, 15)],
    )
    report = run_score([t], [r])
    assert report["extraction"]["unprinted_values"] == {"raw_code": 1, "unit_price": 1}
    assert report["extraction"]["total"] == 3 + 4 + 3  # 採点の分母は変わらない
    flags = report["flags"]
    assert flags["unprinted_value_flags"] == 1  # 紙に無い単価への指摘
    assert flags["not_printed_flags"] == 0
    assert flags["precision"] == {"correct": 0, "total": 0}
    assert "紙に無い値を出した" in score.render(report)


def _rendered(node: ast.expr) -> str | None:
    """文字列の定数・f-string を、差し込み口を `{}` にした文字列にする（それ以外は None）。"""
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        parts: list[str] = []
        for v in node.values:
            if isinstance(v, ast.Constant) and isinstance(v.value, str):
                parts.append(v.value)
            else:
                parts.append("{}")
        return "".join(parts)
    return None


def reason_literals(path: Path) -> set[str]:
    """係のモジュールにある止まる理由の文の断片。

    「ください」「行目」「でした」のどれかを含む文字列の定数と f-string（差し込み口は `{}`）を
    拾う（docstring・PROMPT の代入・f-string の部品は除く）。理由の文はどれもこの印を含む前提で、
    印を含まない理由の文を係が足すと、このテストでは見つからない。
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip: set[int] = set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Module | ast.FunctionDef | ast.ClassDef)
            and node.body
            and isinstance(first := node.body[0], ast.Expr)
        ):
            skip.add(id(first.value))
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and "PROMPT" in t.id for t in node.targets
        ):
            skip.add(id(node.value))
        if isinstance(node, ast.JoinedStr):
            skip |= {id(v) for v in node.values}  # f-string の部品は f-string ごと拾う
    found: set[str] = set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.expr) or id(node) in skip:
            continue
        text = _rendered(node)
        if text is not None and any(m in text for m in ("ください", "行目", "でした")):
            found.add(text)
    return found


CLERKS = [extraction, matching, allocation, intake]


def test_reason_table_covers_every_clerk_reason() -> None:
    """係が理由の文を足したら、ここで落ちる（score.REASON_RULES に1行足す）。"""
    found: set[str] = set()
    for module in CLERKS:
        assert module.__file__ is not None
        found |= reason_literals(Path(module.__file__))
    covered = {tpl for rule in score.REASON_RULES for tpl in rule.templates}
    assert found - covered == set(), "reason templates not in score.REASON_RULES"
    assert covered - found == set(), "score.REASON_RULES lists templates no clerk has"


@pytest.mark.parametrize(
    ("reason", "key", "line", "field"),
    [
        (
            extraction.LOW_CONFIDENCE.format(subject="注文番号"),
            "low_confidence_header",
            None,
            "order_number",
        ),
        (
            extraction.LOW_CONFIDENCE.format(subject="希望納期"),
            "low_confidence_header",
            None,
            "requested_date",
        ),
        (
            extraction.LOW_CONFIDENCE.format(subject="12行目の品名"),
            "low_confidence_line",
            12,
            "raw_name",
        ),
        (
            extraction.LOW_CONFIDENCE.format(subject="2行目の品番"),
            "low_confidence_line",
            2,
            "raw_code",
        ),
        (extraction.LOW_CONFIDENCE.format(subject="2行目の単位"), "low_confidence_line", 2, "unit"),
        (
            extraction.LOW_CONFIDENCE.format(subject="2行目の単価"),
            "low_confidence_line",
            2,
            "unit_price",
        ),
        (extraction.missing_quantity(3), "missing_quantity", 3, "quantity"),
        (extraction.NO_LINES, "no_lines", None, None),
        (matching.undecided(4), "undecided", 4, "product"),
        (matching.quantity_far(4, 12.5), "quantity_far", 4, "quantity"),
        (matching.price_differs(4, 1200), "price_differs", 4, "unit_price"),
        (matching.EMPTY_MASTER, "empty_master", None, "product"),
        (allocation.no_product(5), "no_product", 5, "product"),
        (allocation.no_quantity(5), "no_quantity", 5, "quantity"),
        (allocation.no_inventory(5), "no_inventory", 5, None),
        (allocation.shortage(5, "六角ボルト M8x30", 100, 3), "shortage", 5, None),
        (allocation.shortage(5, "六角ボルト", 100, 3, date(2026, 12, 1)), "shortage", 5, None),
        (allocation.too_late(5, date(2026, 12, 1)), "too_late", 5, None),
        (allocation.too_late(5, date(2026, 12, 1), date(2026, 12, 2)), "too_late", 5, None),
        (allocation.no_lead_time(5), "no_lead_time", 5, None),
        (intake.UNKNOWN_CUSTOMER, "unknown_customer", None, "customer_code"),
        (intake.not_an_order("quote_request"), "not_an_order", None, None),
        (intake.MULTIPLE_ORDERS, "multiple_orders", None, None),
    ],
)
def test_clerk_reasons_map_to_fields(
    reason: str, key: str, line: int | None, field: str | None
) -> None:
    parsed = score.parse_reason(reason)
    assert parsed.rule is not None and parsed.rule.key == key
    assert (parsed.line, parsed.field) == (line, field)
    assert sum(1 for r in score.REASON_RULES if r.pattern.search(reason)) == 1


def test_stock_reasons_are_business_stops() -> None:
    business = {r.key for r in score.REASON_RULES if r.kind == "business"}
    assert business == {"no_inventory", "shortage", "too_late", "no_lead_time", "empty_master"}


# ---- 時間と費用 ----


def test_time_mean_median_p90() -> None:
    ts = [truth(f"order-{i:04d}.pdf", LINES2) for i in range(1, 11)]
    rs = [result(t, elapsed_ms=1000 * i) for i, t in enumerate(ts, start=1)]
    time = run_score(ts, rs)["time"]
    assert time["orders"] == 10
    assert time["mean_ms"] == pytest.approx(5500)
    assert time["median_ms"] == pytest.approx(5500)
    assert time["p90_ms"] == 9000  # 最も近い順位（10件の9番目）


PRICES = {
    "currency": "USD",
    "models": {
        "m-flash": {"input_per_1m": 1.0, "output_per_1m": 10.0, "source": "x", "as_of": "d"},
        "m-lite": {"input_per_1m": 0.5, "output_per_1m": 2.0, "source": "x", "as_of": "d"},
        "m-embed": {"input_per_1m": 0.2, "output_per_1m": 0.0, "source": "x", "as_of": "d"},
    },
}


def _runs() -> list[dict[str, Any]]:
    return [
        stage_run("intake", "m-lite", (1000, 100)),
        # runner は失敗した試行に model もトークン数も書かない（再試行の前は outcome が null、
        # 最後は failed）。費用に入らないので、件数だけ数える
        stage_run("extraction", outcome=None, error_class="LlmOutputError"),
        stage_run("extraction", outcome="failed", error_class="LlmOutputError"),
        # 応答の model が版付きの名前でも、その段階の設定のモデルの単価を使う
        stage_run("extraction", "m-flash-001", (5000, 2000)),
        stage_run("matching", "m-embed", (100, 0)),
        stage_run("allocation"),
        stage_run("allocation", outcome="failed", error_class="OperationalError"),  # AI でない
        stage_run("reply", "m-lite", (1000, 500)),
    ]


def test_cost_from_tokens_and_prices() -> None:
    t = truth(lines=LINES2)
    report = run_score(
        [t],
        [result(t, stage_runs=_runs())],
        PRICES,
        master_embedding={"model": "m-embed", "input_tokens": 600, "calls": 1},
    )
    cost = report["cost"]
    stages = {s["stage"]: s for s in cost["stages"]}
    assert stages["extraction"]["input_tokens"] == 5000
    assert stages["extraction"]["runs"] == 1
    assert stages["extraction"]["unrecorded_failed"] == 2
    assert stages["extraction"]["cost"] == pytest.approx((5000 * 1.0 + 2000 * 10.0) / 1e6)
    assert stages["intake"]["cost"] == pytest.approx((1000 * 0.5 + 100 * 2.0) / 1e6)
    assert "allocation" not in stages  # AI を使わない段階
    assert cost["unrecorded_failed"] == 2
    assert cost["master_embedding"]["cost"] == pytest.approx(600 * 0.2 / 1e6)
    expected = (
        (5000 * 1.0 + 2000 * 10.0) / 1e6
        + (1000 * 0.5 + 100 * 2.0) / 1e6
        + (100 * 0.2) / 1e6
        + (1000 * 0.5 + 500 * 2.0) / 1e6
        + 600 * 0.2 / 1e6
    )
    assert cost["total"] == pytest.approx(expected)
    assert cost["per_order"] == pytest.approx(expected)
    md = score.render(report)
    assert "トークン数の記録が無い失敗した試行: 2（費用に含まれない。実際より少ない可能性）" in md
    assert "失敗した試行の分も含む" not in md


def test_unverified_or_missing_prices_make_cost_unknown() -> None:
    prices = json.loads(json.dumps(PRICES))
    prices["models"]["m-embed"] = {
        "input_per_1m": None,
        "output_per_1m": None,
        "unverified": True,
        "source": "x",
        "as_of": "d",
    }
    assert score.unit_prices(prices, "m-embed") is None
    assert score.unit_prices(prices, "m-flash") == (1.0, 10.0)
    assert score.unit_prices(prices, "nothing") is None
    t = truth(lines=LINES2)
    report = run_score([t], [result(t, stage_runs=_runs())], prices)
    stages = {s["stage"]: s for s in report["cost"]["stages"]}
    assert stages["matching"]["cost"] is None
    assert stages["extraction"]["cost"] is not None
    assert report["cost"]["total"] is None
    md = score.render(report)
    assert "不明" in md
    # トークン数の無い（null の）試行も「不明」
    runs = _runs()
    runs[0]["input_tokens"] = None
    report = run_score([t], [result(t, stage_runs=runs)], PRICES)
    stages = {s["stage"]: s for s in report["cost"]["stages"]}
    assert stages["intake"]["cost"] is None
    assert stages["intake"]["unknown_runs"] == 1


def test_unknown_token_counts_show_as_unknown() -> None:
    """トークン数が null（埋め込みの応答に数が無かった）の試行は、0 と数えず「不明」と出す。"""
    t = truth(lines=LINES2)
    runs = _runs()
    matching = next(r for r in runs if r["stage"] == "matching")
    matching["input_tokens"] = None
    report = run_score(
        [t],
        [result(t, stage_runs=runs)],
        PRICES,
        master_embedding={"model": "m-embed", "input_tokens": None, "calls": 1},
    )
    stages = {s["stage"]: s for s in report["cost"]["stages"]}
    assert stages["matching"]["unknown_tokens"] == 1
    assert stages["intake"]["unknown_tokens"] == 0
    assert report["cost"]["master_embedding"]["cost"] is None
    md = score.render(report)
    assert "| matching | m-embed | 1 | 不明 | 0 | 不明 |" in md
    assert "| 品番マスタの埋め込み（1回だけ） | m-embed | — | 不明 | 0 | 不明 |" in md


def test_prices_file_cites_its_sources() -> None:
    table = json.loads((REPO / "data" / "eval" / "prices.json").read_text(encoding="utf-8"))
    assert table["currency"] == "USD"
    for model in ("gemini-3.5-flash", "gemini-3.1-flash-lite", "gemini-embedding-001"):
        entry = table["models"][model]
        assert entry["source"].startswith("https://cloud.google.com/")
        date.fromisoformat(entry["as_of"])
        if entry.get("unverified"):
            assert entry["input_per_1m"] is None and entry["output_per_1m"] is None
        else:
            assert entry["input_per_1m"] > 0 and entry["output_per_1m"] >= 0


# ---- 報告 ----


def _sample_report() -> dict[str, Any]:
    a = truth("order-0001.pdf", LINES2, customer="C001", template="grid")
    b = truth(
        "order-0002.pdf",
        LINES2,
        customer="C002",
        template="memo",
        variations=["name_abbrev", "date_no_year"],
    )
    got_b = from_truth(b)
    got_b[1]["quantity"] = 99
    raw_b = {
        "order_number": {"value": b["order_number"], "confidence": 0.9},
        "requested_date": {"value": b["requested_date"], "confidence": 0.9},
        "lines": [
            {f: {"value": ln[f], "confidence": 0.9} for f in score.LINE_FIELDS} | {"line_no": 1}
            for ln in got_b
        ],
    }
    stray = result(truth("order-9999.pdf", LINES2))  # 組に無いファイルの結果
    return run_score([a, b], [result(a), result(b, got_b, raw=raw_b), stray], PRICES)


def test_report_has_target_table_and_breakdowns() -> None:
    report = _sample_report()
    assert [t["key"] for t in report["targets"]] == ["extraction", "matching_top3"]
    assert report["targets"][0]["target"] == 0.90
    assert report["targets"][1]["target"] == 0.95
    assert {r["key"] for r in report["breakdowns"]["customer"]} == {"C001", "C002"}
    assert {r["key"] for r in report["breakdowns"]["template"]} == {"grid", "memo"}
    variations = {r["key"]: r for r in report["breakdowns"]["variation"]}
    assert variations["name_abbrev"]["orders"] == 1
    assert "傾き 0〜1°" in variations  # skew は角度の幅でまとめる
    assert not any(k.startswith("template:") for k in variations)
    [err] = report["errors"]
    assert err == {
        "file": "order-0002.pdf",
        "line": 2,
        "field": "quantity",
        "truth": 10,
        "got": 99,
        "raw": 99,
        "note": None,
    }

    md = score.render(report)
    headings = [ln for ln in md.splitlines() if ln.startswith("#")]
    assert headings[1] == "## 達成目標との比較"  # 目標の表が先頭
    for h in (
        "## 指標",
        "## 内訳",
        "### 取引先ごと",
        "### 書式ごと",
        "### ゆらぎごと",
        "## 確認の基準の当たり具合",
        "## 処理時間と費用",
        "## 誤りの例",
        "## 数え方",
    ):
        assert h in headings, h
    target_table = md.split("## 達成目標との比較", 1)[1].split("\n## ", 1)[0]
    assert "項目単位の抽出正解率" in target_table and "90%以上" in target_table
    assert "品番照合の正解率（上位3件以内）" in target_table and "95%以上" in target_table
    assert "| order-0002.pdf | 2 | 数量 | 10 | 99 |" in md
    assert "（25/26）" in md  # 分子と分母
    assert "組に無いファイルの結果: 1件" in md and "order-9999.pdf" in md


def test_error_examples_are_capped_and_spread_over_fields_and_orders() -> None:
    ts = [truth(f"order-{i:04d}.pdf", LINES2) for i in range(1, 31)]
    rs: list[dict[str, Any]] = []
    for t in ts:
        got = from_truth(t)
        for ln in got:
            ln["unit"], ln["quantity"] = "箱", 1
        # 見出しの誤りがどの注文でも先に来ても、例が見出しだけで埋まらない
        rs.append(result(t, got, header={"order_number": "X"}))
    report = run_score(ts, rs)
    examples = report["errors"]
    assert len(examples) == score.MAX_ERROR_EXAMPLES == 20
    assert len({e["file"] for e in examples}) == 20  # 注文が重ならない
    assert Counter(e["field"] for e in examples) == {
        "order_number": 7,
        "quantity": 7,
        "unit": 6,
    }  # 項目を順に回す（項目の並びは見出し → 明細）
    assert report["error_total"] == 30 * 5


# ---- コマンド ----


def _write_set_and_run(tmp: Path, truths: list[dict[str, Any]]) -> tuple[Path, Path]:
    set_dir = tmp / "sets" / "v1"
    (set_dir / "files").mkdir(parents=True)
    for t in truths:
        (set_dir / "files" / t["file"].replace(".pdf", ".json")).write_text(
            json.dumps(t, ensure_ascii=False), encoding="utf-8"
        )
    (set_dir / "manifest.json").write_text('{"set": "v1"}', encoding="utf-8")
    sha = hashlib.sha256((set_dir / "manifest.json").read_bytes()).hexdigest()
    run_dir = tmp / "runs" / "20261204-100000-baseline"
    run_dir.mkdir(parents=True)
    run = run_json(label="baseline", set_manifest_sha256=sha)
    run["started_at"] = "2026-12-04T16:00:00+00:00"  # 日本時間では 12月5日
    (run_dir / "run.json").write_text(json.dumps(run), encoding="utf-8")
    (run_dir / "results.jsonl").write_text(
        "".join(json.dumps(result(t), ensure_ascii=False) + "\n" for t in truths),
        encoding="utf-8",
    )
    return set_dir.parent, run_dir


def test_main_writes_markdown_and_json(tmp_path: Path) -> None:
    truths = [truth("order-0001.pdf", LINES2), truth("order-0002.pdf", LINES2)]
    sets, run_dir = _write_set_and_run(tmp_path, truths)
    prices = tmp_path / "prices.json"
    prices.write_text(json.dumps(PRICES), encoding="utf-8")
    reports = tmp_path / "reports"
    argv = [str(run_dir), "--set", "v1", "--sets-dir", str(sets), "--reports-dir", str(reports)]
    md_path, json_path = score.main([*argv, "--prices", str(prices)])
    assert md_path == reports / "2026-12-05-baseline.md"
    assert json_path == reports / "2026-12-05-baseline.json"
    data = json.loads(json_path.read_text(encoding="utf-8"))
    assert data["extraction"] == data["extraction"] | {"correct": 26, "total": 26}
    assert data["run"]["dir"] == run_dir.name
    assert md_path.read_text(encoding="utf-8").startswith("# 評価の報告")
    # 同じ回をもう一度採点すると上書き、別の回なら名前を変えて残す
    assert score.main([*argv, "--prices", str(prices)])[0] == md_path
    other = run_dir.with_name("20261204-110000-baseline")
    other.mkdir()
    for f in ("run.json", "results.jsonl"):
        (other / f).write_bytes((run_dir / f).read_bytes())
    argv[0] = str(other)
    assert score.main([*argv, "--prices", str(prices)])[0] == reports / "2026-12-05-baseline-2.md"


def test_main_refuses_a_run_of_another_set_version(tmp_path: Path) -> None:
    truths = [truth("order-0001.pdf", LINES2)]
    sets, run_dir = _write_set_and_run(tmp_path, truths)
    (sets / "v1" / "manifest.json").write_text('{"set": "v1", "changed": 1}', encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        score.main([str(run_dir), "--set", "v1", "--sets-dir", str(sets)])
    assert e.value.code == 2
