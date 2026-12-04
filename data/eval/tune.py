"""評価の結果から、確認の基準を変えたときの「止まる注文の割合」と「誤りの見逃し率」を試算する。

    uv run --project services/backend python data/eval/tune.py \\
        data/eval/runs/<日時>-<label> --set v1

報告は `data/eval/reports/<日本時間の今日>-tuning.md`（`--out` で変えられる）。パイプラインは
流し直さない（AI も DB も使わない）。結果の記録だけから、次のように試算する:

- 読取: 記録した AI の答え（`extraction_raw`）を、基準を変えて係の確かめ（`extraction.clean`）に
  通す。止まる理由が出れば読取で止まる。
- 照合: 記録した決め方（`stage_runs` の照合の `output.lines[].method`）と候補の類似度（小数4桁）を
  `matching.decides` に通す。品番・品名の一致（code・name）で決まった行は基準に依らず決まる。
  決まった行は、品番マスタの単価（`data/samples/products.csv`）と注文書の単価を比べる（係と同じ）。
  数量の確かめは確定した注文の平均と比べるが、評価の会社には確定した注文が無いので起きない。
- 誤りと「知らされた」は `score.py` の規則のまま（固定）。誤りは読取の項目（印字の無い項目は除く）
  と照合の上位1件。取引先（受付）は基準で変わらないので入れない。止まった段階の理由が誤りの
  （行・項目）を指せば知らされた（`score.reason_targets`）。数えるのは、その項目を出す段階まで
  進む注文の誤りだけ。見逃し率 = 1 − 知らされた / 誤り。
- 止まる注文 = 受付・読取・照合の確認待ちで止まる注文（在庫係の止まりは業務の止まりで入れない）。
- 行の対応づけの外れ（正解の行に対応する読んだ行が無い）の誤りは、どの基準でも知らされたに
  ならない（指摘は読んだ行＝余分な行を指す）。推奨はこれを除いた見逃し率（`aligned`）で決め、
  除かない値（`all`）も並べる。
- 印字の無い項目（値は正しく空）への指摘だけで止まる注文は、読取の不具合（基準線の報告の原因1）で、
  基準の効き目ではない。表に別に数える。読取の係は段4の Task 6 から値の無い品番・単価を指摘しない
  ので、今の `clean` で試算すると 0 になる（基準線の回では、それで読取に止まった注文が照合の記録の
  無いまま照合へ進み、「試算できない」に数える）。
- 推奨: 見逃し率が `MISS_MAX` 以下の値のうち、止まる注文がいちばん少ない値。同じなら今の値に
  近いほう、それも同じなら厳しいほう。すべての注文を止める値（確かめる意味が無い）と、試算できない
  注文（基準線では読取で止まり、照合の記録の無い注文が照合へ進む）のある値は推奨しない。読取の
  確信度と、照合の2つの基準は別々に選ぶ。

傾きの補正（既定で行う。`--no-skew` で省く）: 組の PDF を取り込みと同じ形の画像にし
（`documents.validate.render_pages`・`preprocess.page_gray`）、`preprocess.skew_search` の角度と
倍率から、補正の基準（`SKEW_MARGIN`）を変えたときの補正しすぎ・不足を数える。正解の `skew_deg` は
PIL の `Image.rotate` の角度（正 = 反時計回りに傾けた）、推定の角度は直す向きの
`cv2.getRotationMatrix2D` の角度（正 = 反時計回りに回す）なので、直すべき角度は −skew_deg。

報告の末尾の `HAND_MARK` から下は手で書く節（決めたこと）で、作り直しても残す。
"""

import argparse
import csv
import hashlib
import json
import math
import sys
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Literal, cast
from zoneinfo import ZoneInfo

EVAL = Path(__file__).resolve().parent
REPO = EVAL.parents[1]
sys.path.insert(0, str(EVAL))
import score  # noqa: E402  (誤りと知らされた項目の数え方は採点と同じ)

from juhacchu.contract.api_schemas import ReviewCriteria  # noqa: E402
from juhacchu.documents.validate import render_pages  # noqa: E402
from juhacchu.pipeline import matching, preprocess  # noqa: E402
from juhacchu.pipeline.extraction import ExtractionOutput, clean  # noqa: E402

TOKYO = ZoneInfo("Asia/Tokyo")
PRODUCTS = REPO / "data" / "samples" / "products.csv"
MISS_MAX = 0.05
CONFIDENCE_GRID = (0.5, 0.6, 0.7, 0.8, 0.85, 0.9, 0.95, 0.96, 0.97, 0.98, 0.99, 1.0)
SIMILARITY_GRID = (0.3, 0.4, 0.5, 0.6, 0.7, 0.75, 0.8)
MARGIN_GRID = (0.0, 0.01, 0.02, 0.03, 0.04, 0.05, 0.06, 0.08, 0.1)
SKEW_MARGIN_GRID = (1.0, 1.1, 1.2, 1.3, 1.5, 2.0, 3.0)
# 補正の後に残った傾きがこれ未満なら合う（前処理が直さない小さな傾きと同じ）
SKEW_TOLERANCE = preprocess.MIN_SKEW_DEGREES
HAND_MARK = "<!-- ここから下は手で書く節（tune.py は作り直しても残す） -->"
_HAND_TEMPLATE = "\n## 決めたこと\n\n（まだ書いていない）\n"

Stage = Literal["extraction", "matching"]
Basis = Literal["aligned", "all"]
_STOP_STAGES = ("intake", "extraction", "matching")


@dataclass(frozen=True)
class Criteria:
    confidence: float  # extraction_confidence_min
    similarity: float  # match_similarity_min
    margin: float  # match_margin_min


@dataclass(frozen=True)
class MatchLine:
    line_no: int  # 読んだ行の番号
    method: str
    scores: tuple[float, ...]
    top_code: str | None  # 決まれば決まる品番（候補の1位。locked は人が選んだ品番）
    unit_price: int | None


@dataclass(frozen=True)
class ErrorItem:
    key: score.Key
    stage: Stage
    artefact: bool  # 行の対応づけの外れ


@dataclass(frozen=True)
class Prepared:
    o: score.OrderScore
    raw: ExtractionOutput | None
    lines: list[MatchLine] | None  # 照合の記録が無ければ None
    errors: list[ErrorItem]
    recorded_stop: str | None  # 記録で確認待ちに止まった段階（受付・読取・照合）


@dataclass(frozen=True)
class Sim:
    stop: str | None  # 基準で止まる段階（止まらなければ None）
    unknown: bool = False
    bug_only: bool = False
    counted: tuple[tuple[ErrorItem, bool], ...] = ()  # 数えた誤りと、知らされたか


@dataclass
class Row:
    criteria: Criteria
    orders: int = 0
    stopped: int = 0
    stopped_by: Counter[str] = field(default_factory=Counter[str])
    bug_only: int = 0
    unknown: int = 0
    # (段階, 数え方) → (知らされた, 誤り)
    errors: dict[tuple[Stage, Basis], tuple[int, int]] = field(
        default_factory=dict[tuple[Stage, Basis], tuple[int, int]]
    )

    def miss(self, stage: Stage | None = None, basis: Basis = "aligned") -> float | None:
        """見逃し率（`stage` が None なら読取と照合の合計）。誤りが無ければ None。"""
        stages: tuple[Stage, ...] = (stage,) if stage else ("extraction", "matching")
        caught = sum(self.errors.get((s, basis), (0, 0))[0] for s in stages)
        total = sum(self.errors.get((s, basis), (0, 0))[1] for s in stages)
        return None if total == 0 else 1 - caught / total


@dataclass(frozen=True)
class Tuning:
    current: Criteria
    confidence_rows: list[Row]
    matching_rows: list[Row]
    confidence_pick: Row | None
    matching_pick: Row | None
    joint: Row
    mismatches: list[str]  # 今の基準での試算が記録と合わない注文
    artefact_lines: dict[str, list[int]]  # 注文 → 対応づけの外れた正解の行


# ---- 記録を読む ----


def _dict(value: object) -> dict[str, Any]:
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def _list(value: object) -> list[Any]:
    return cast(list[Any], value) if isinstance(value, list) else []


def _matching_output(result: Mapping[str, Any]) -> dict[str, Any] | None:
    runs = [
        r
        for r in _list(result.get("stage_runs"))
        if _dict(r).get("stage") == "matching" and _dict(r).get("outcome") == "committed"
    ]
    return _dict(runs[-1].get("output")) if runs else None


def prepare(truth: dict[str, Any], result: dict[str, Any] | None) -> Prepared:
    o = score.score_order(truth, result)
    raw_json = (result or {}).get("extraction_raw")
    raw = ExtractionOutput.model_validate(raw_json) if raw_json else None
    output = _matching_output(result or {}) if "matching" in o.committed else None
    lines: list[MatchLine] | None = None
    if output is not None:
        got = {g["line_no"]: _dict(g) for g in _list((result or {}).get("lines"))}
        lines = []
        for ln in map(_dict, _list(output.get("lines"))):
            candidates = [_dict(c) for c in _list(ln.get("candidates"))]
            line = got.get(ln["line_no"], {})
            method = str(ln.get("method"))
            # 人が選んだ品番（locked）は候補が空なので、明細の品番（照合が変えない）を使う
            top = (
                _dict(line.get("product")).get("code")
                if method == "locked"
                else (candidates[0].get("code") if candidates else None)
            )
            lines.append(
                MatchLine(
                    int(ln["line_no"]),
                    method,
                    tuple(float(c["score"]) for c in candidates),
                    top,
                    line.get("unit_price"),
                )
            )
    errors: list[ErrorItem] = []
    for c in [*o.cells, *o.products]:
        stage = score.FIELD_STAGE[c.field]
        if c.correct or stage not in ("extraction", "matching"):
            continue
        errors.append(ErrorItem((c.line, c.field), stage, c.line in o.unaligned))
    final = _dict((result or {}).get("final"))
    stopped = final.get("status") == "needs_review" and final.get("stage") in _STOP_STAGES
    return Prepared(o, raw, lines, errors, str(final["stage"]) if stopped else None)


def criteria_of(run: Mapping[str, Any], results: Sequence[Mapping[str, Any]]) -> Criteria:
    """その回の基準。`match_margin_min` が run.json に無い回（基準線）は照合の記録から読む。"""
    recorded = dict(_dict(run.get("review_criteria")))
    if "match_margin_min" not in recorded:
        for r in results:
            for s in map(_dict, _list(r.get("stage_runs"))):
                margin = _dict(s.get("input")).get("match_margin_min")
                if s.get("stage") == "matching" and margin is not None:
                    recorded["match_margin_min"] = margin
                    break
            if "match_margin_min" in recorded:
                break
    c = ReviewCriteria.model_validate(recorded)
    return Criteria(c.extraction_confidence_min, c.match_similarity_min, c.match_margin_min)


def load_prices(path: Path) -> dict[str, int]:
    """品番マスタの単価（品番 → 円）。単価の無い品番は載せない。"""
    with path.open(encoding="utf-8", newline="") as f:
        return {
            row["code"]: int(row["unit_price"])
            for row in csv.DictReader(f)
            if (row.get("unit_price") or "").strip()
        }


# ---- 試算 ----


def _stopped(p: Prepared, stage: str, reasons: Sequence[str], errors: Iterable[ErrorItem]) -> Sim:
    caught: set[score.Key] = set()
    skipped: list[bool] = []
    for text in reasons:
        t = score.reason_targets(p.o, score.parse_reason(text))
        caught |= t.keys
        skipped.append(t.skipped == "not_printed")
    counted = tuple((e, e.key in caught) for e in errors)
    return Sim(stage, bug_only=bool(skipped) and all(skipped), counted=counted)


def _matching_reasons(
    lines: Sequence[MatchLine], k: Criteria, prices: Mapping[str, int]
) -> list[str]:
    reasons: list[str] = []
    for ln in lines:
        exact = ln.method in ("code", "name", "locked")
        if not exact and not matching.decides(ln.scores, k.similarity, k.margin):
            reasons.append(matching.undecided(ln.line_no))
            continue
        master = prices.get(ln.top_code or "")
        if master is not None and ln.unit_price is not None and ln.unit_price != master:
            reasons.append(matching.price_differs(ln.line_no, master))
    return reasons


def simulate(p: Prepared, k: Criteria, prices: Mapping[str, int]) -> Sim:
    if p.raw is None or "extraction" not in p.o.committed:
        return Sim(p.recorded_stop or "intake")  # 読取まで進まない（受付で止まった）
    extraction_errors = [e for e in p.errors if e.stage == "extraction"]
    reasons = clean(p.raw, k.confidence).reasons
    if reasons:
        return _stopped(p, "extraction", reasons, extraction_errors)
    if p.lines is None:
        return Sim(None, unknown=True)  # 照合の記録が無いのに照合へ進む
    reasons = _matching_reasons(p.lines, k, prices)
    if reasons:
        return _stopped(p, "matching", reasons, p.errors)
    return Sim(None, counted=tuple((e, False) for e in p.errors))


def aggregate(prepared: Sequence[Prepared], k: Criteria, prices: Mapping[str, int]) -> Row:
    row = Row(k)
    tally: dict[tuple[Stage, Basis], list[int]] = {
        (s, b): [0, 0] for s in ("extraction", "matching") for b in ("aligned", "all")
    }
    for p in prepared:
        if p.o.broken:
            continue  # 失敗・打ち切り・結果なしは試算しない
        sim = simulate(p, k, prices)
        row.orders += 1
        row.unknown += sim.unknown
        if sim.stop is not None:
            row.stopped += 1
            row.stopped_by[sim.stop] += 1
            row.bug_only += sim.bug_only
        for e, caught in sim.counted:
            for basis in ("aligned", "all"):
                if basis == "aligned" and e.artefact:
                    continue
                tally[(e.stage, basis)][0] += caught
                tally[(e.stage, basis)][1] += 1
    row.errors = {key: (v[0], v[1]) for key, v in tally.items()}
    return row


def _grid(values: Iterable[float], current: float) -> list[float]:
    return sorted({*values, current})


def pick(rows: Sequence[Row], stage: Stage, current: Criteria) -> Row | None:
    """見逃し率（対応づけの外れを除く）が `MISS_MAX` 以下で、止まる注文がいちばん少ない行。
    すべての注文を止める行と、試算できない注文のある行は選ばない。"""
    ok = [
        r
        for r in rows
        if r.unknown == 0
        and r.stopped < r.orders
        and ((m := r.miss(stage)) is None or m <= MISS_MAX + 1e-12)
    ]
    if not ok:
        return None
    fewest = min(r.stopped for r in ok)

    def distance(r: Row) -> float:
        c = r.criteria
        return (
            abs(c.confidence - current.confidence)
            + abs(c.similarity - current.similarity)
            + abs(c.margin - current.margin)
        )

    def strictness(r: Row) -> float:
        return r.criteria.confidence + r.criteria.similarity + r.criteria.margin

    return min((r for r in ok if r.stopped == fewest), key=lambda r: (distance(r), -strictness(r)))


def tune(
    truths: Sequence[dict[str, Any]],
    results: Sequence[dict[str, Any]],
    current: Criteria,
    prices: Mapping[str, int],
    *,
    confidence_grid: Iterable[float] = CONFIDENCE_GRID,
    similarity_grid: Iterable[float] = SIMILARITY_GRID,
    margin_grid: Iterable[float] = MARGIN_GRID,
) -> Tuning:
    by_file = {r["file"]: r for r in results}
    prepared = [prepare(t, by_file.get(t["file"])) for t in truths]
    confidence_rows = [
        aggregate(prepared, Criteria(c, current.similarity, current.margin), prices)
        for c in _grid(confidence_grid, current.confidence)
    ]
    matching_rows = [
        aggregate(prepared, Criteria(current.confidence, s, m), prices)
        for s in _grid(similarity_grid, current.similarity)
        for m in _grid(margin_grid, current.margin)
    ]
    c_pick = pick(confidence_rows, "extraction", current)
    m_pick = pick(matching_rows, "matching", current)
    joint = aggregate(
        prepared,
        Criteria(
            c_pick.criteria.confidence if c_pick else current.confidence,
            m_pick.criteria.similarity if m_pick else current.similarity,
            m_pick.criteria.margin if m_pick else current.margin,
        ),
        prices,
    )
    mismatches = [
        f"{p.o.file}: 記録 {p.recorded_stop or '止まらない'}、試算 {sim.stop or '止まらない'}"
        for p in prepared
        if not p.o.broken
        and (sim := simulate(p, current, prices)).stop != p.recorded_stop
        and not sim.unknown
    ]
    artefacts = {p.o.file: list(p.o.unaligned) for p in prepared if p.o.unaligned}
    return Tuning(
        current, confidence_rows, matching_rows, c_pick, m_pick, joint, mismatches, artefacts
    )


# ---- 傾きの補正 ----


@dataclass(frozen=True)
class SkewSample:
    file: str
    page: int
    truth: float  # 正解の skew_deg（PIL の rotate の角度）
    angle: float  # skew_search の角度（直す向き）
    ratio: float  # その角度の点数が 0° の何倍か

    @property
    def needed(self) -> float:
        """直すべき角度（cv2 の向き）。"""
        return -self.truth


@dataclass(frozen=True)
class SkewRow:
    margin: float
    counts: Counter[str]
    mean_residual: float  # 補正の後に残った傾きの絶対値の平均


SKEW_CLASSES = {
    "ok": "合う",
    "untouched": "直さない（傾いたまま）",
    "under": "不足",
    "over": "しすぎ",
    "wrong_way": "逆向き",
}


def skew_class(needed: float, applied: float) -> str:
    residual = needed - applied
    if abs(residual) < SKEW_TOLERANCE:
        return "ok"
    if applied == 0:
        return "untouched"
    if math.copysign(1, applied) != math.copysign(1, needed):
        return "wrong_way"
    return "over" if abs(applied) > abs(needed) else "under"


def applied_skew(s: SkewSample, margin: float) -> float:
    """倍率の基準 `margin` のとき、前処理が実際に回す角度（回さなければ 0）。"""
    angle = s.angle if s.ratio >= margin else 0.0
    return angle if preprocess.applies(angle) else 0.0


def skew_samples(set_dir: Path) -> list[SkewSample]:
    samples: list[SkewSample] = []
    for truth_path in sorted((set_dir / "files").glob("*.json")):
        t = json.loads(truth_path.read_text(encoding="utf-8"))
        pdf = (set_dir / "files" / t["file"]).read_bytes()
        for page, png in enumerate(render_pages(pdf, "pdf"), start=1):
            angle, ratio = preprocess.skew_search(preprocess.page_gray(png))
            samples.append(SkewSample(t["file"], page, float(t["skew_deg"]), angle, ratio))
    return samples


def skew_table(samples: Sequence[SkewSample], margins: Iterable[float]) -> list[SkewRow]:
    rows: list[SkewRow] = []
    for margin in margins:
        counts: Counter[str] = Counter({k: 0 for k in SKEW_CLASSES})
        residuals: list[float] = []
        for s in samples:
            applied = applied_skew(s, margin)
            counts[skew_class(s.needed, applied)] += 1
            residuals.append(abs(s.needed - applied))
        mean = sum(residuals) / len(residuals) if residuals else 0.0
        rows.append(SkewRow(margin, counts, mean))
    return rows


# ---- 報告 ----


def _pct(n: int, d: int) -> str:
    return f"{n}/{d}（{100 * n / d:.1f}%）" if d else "—（0/0）"


def _miss(row: Row, stage: Stage | None, basis: Basis = "aligned") -> str:
    stages: tuple[Stage, ...] = (stage,) if stage else ("extraction", "matching")
    caught = sum(row.errors[(s, basis)][0] for s in stages)
    total = sum(row.errors[(s, basis)][1] for s in stages)
    return _pct(total - caught, total)


def _table(head: Sequence[str], rows: Iterable[Sequence[str]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    out += ["| " + " | ".join(r) + " |" for r in rows]
    return out


def _value(v: float, current: float) -> str:
    return f"{v:g}（今の値）" if math.isclose(v, current) else f"{v:g}"


def _criteria_text(c: Criteria) -> str:
    return (
        f"extraction_confidence_min {c.confidence:g}・match_similarity_min {c.similarity:g}・"
        f"match_margin_min {c.margin:g}"
    )


def render(t: Tuning, run: Mapping[str, Any], skew: Sequence[SkewSample] | None) -> str:
    cur = t.current
    now = next(r for r in t.confidence_rows if r.criteria == cur)
    out = [
        f"# 確認の基準の見直し: {run.get('set')} / {run.get('label')}",
        "",
        f"- 結果のフォルダ: `{run.get('dir')}`、AI: {run.get('llm')}、"
        f"コード: {_dict(run.get('git')).get('commit')}",
        f"- その回の基準: {_criteria_text(cur)}",
        f"- 試算した注文: {now.orders}件（失敗・途中で打ち切り・結果なしは除く）",
        "- `tune.py` が書いた表（パイプラインは流し直さない）。数え方は `tune.py` の冒頭と"
        " `data/eval/README.md` の「6. 基準の見直し」。",
        "",
        "## 記録との突き合わせ",
        "",
        f"その回の基準での試算が、記録の止まった段階（受付・読取・照合の確認待ち）と合わない注文: "
        f"{len(t.mismatches)}件",
    ]
    out += [f"- {m}" for m in t.mismatches]
    if t.artefact_lines:
        lines = "、".join(f"{f} {len(v)}行" for f, v in t.artefact_lines.items())
        out += [
            "",
            f"行の対応づけの外れた正解の行（「すべて」にだけ入る誤り）: {lines}",
        ]
    if now.bug_only:
        out += [
            "",
            f"印字の無い項目への指摘だけで止まる注文（その回の基準で {now.bug_only}件）は、"
            "読取の係が印字の無い（値が正しく空の）項目に確信度 0 を付けて止める不具合で、"
            "基準の効き目ではない（基準線の報告の原因1）。どの値でも 0 より大きければ止まる。",
        ]
    out += [
        "",
        "## 推奨",
        "",
        f"見逃し率（行の対応づけの外れを除く）が {MISS_MAX:.0%} 以下で、止まる注文が"
        "いちばん少ない値（同じなら今の値に近いほう）。すべての注文を止める値は選ばない。",
        "",
    ]

    def pick_text(row: Row | None, stage: Stage) -> str:
        if row is None:
            return (
                f"なし（すべての注文を止める値のほかに、見逃し率 {MISS_MAX:.0%} 以下になる値が"
                "表に無い）"
            )
        c = row.criteria
        value = f"{c.confidence:g}" if stage == "extraction" else f"{c.similarity:g}・{c.margin:g}"
        return f"{value}（止まる {_pct(row.stopped, row.orders)}、見逃し {_miss(row, stage)}）"

    out += _table(
        ["基準", "今の値", "推奨"],
        [
            [
                "読取の確信度の下限",
                f"{cur.confidence:g}（止まる {_pct(now.stopped, now.orders)}、"
                f"見逃し {_miss(now, 'extraction')}）",
                pick_text(t.confidence_pick, "extraction"),
            ],
            [
                "照合の類似度の下限・1位と2位の差の下限",
                f"{cur.similarity:g}・{cur.margin:g}（見逃し {_miss(now, 'matching')}）",
                pick_text(t.matching_pick, "matching"),
            ],
        ],
    )
    j = t.joint
    out += [
        "",
        f"推奨の値をそろえたとき（{_criteria_text(j.criteria)}）: "
        f"止まる {_pct(j.stopped, j.orders)}"
        f"（うち印字の無い項目への指摘だけ {j.bug_only}）、見逃し 読取 {_miss(j, 'extraction')}・"
        f"照合 {_miss(j, 'matching')}・合計 {_miss(j, None)}",
        "",
        "## 読取の確信度の下限（extraction_confidence_min）",
        "",
        f"照合の基準はその回の値（{cur.similarity:g}・{cur.margin:g}）のまま。",
        "",
    ]
    out += _table(
        [
            "値",
            "止まる注文",
            "うち読取",
            "うち照合",
            "うち印字の無い項目への指摘だけ",
            "試算できない",
            "読取の見逃し",
            "読取の見逃し（すべて）",
            "照合の見逃し",
        ],
        (
            [
                _value(r.criteria.confidence, cur.confidence),
                _pct(r.stopped, r.orders),
                str(r.stopped_by["extraction"]),
                str(r.stopped_by["matching"]),
                str(r.bug_only),
                str(r.unknown),
                _miss(r, "extraction"),
                _miss(r, "extraction", "all"),
                _miss(r, "matching"),
            ]
            for r in t.confidence_rows
        ),
    )
    sims = sorted({r.criteria.similarity for r in t.matching_rows})
    margins = sorted({r.criteria.margin for r in t.matching_rows})
    grid = {(r.criteria.similarity, r.criteria.margin): r for r in t.matching_rows}
    head = ["類似度の下限 ＼ 差の下限", *(_value(m, cur.margin) for m in margins)]
    out += [
        "",
        "## 照合の類似度の下限（match_similarity_min）と1位と2位の差の下限（match_margin_min）",
        "",
        f"読取の確信度の下限はその回の値（{cur.confidence:g}）のまま。",
        "",
        "止まる注文:",
        "",
    ]
    out += _table(
        head,
        (
            [_value(s, cur.similarity), *(_pct(grid[(s, m)].stopped, grid[(s, m)].orders)
                                           for m in margins)]
            for s in sims
        ),
    )  # fmt: skip
    bases: tuple[tuple[str, Basis], ...] = (
        ("照合の見逃し", "aligned"),
        ("照合の見逃し（すべて）", "all"),
    )
    for title, basis in bases:
        out += ["", f"{title}:", ""]
        out += _table(
            head,
            (
                [_value(s, cur.similarity), *(_miss(grid[(s, m)], "matching", basis)
                                               for m in margins)]
                for s in sims
            ),
        )  # fmt: skip
    if skew is not None:
        out += render_skew(skew)
    return "\n".join(out) + "\n"


def render_skew(samples: Sequence[SkewSample]) -> list[str]:
    current = preprocess.SKEW_MARGIN
    rows = skew_table(samples, _grid(SKEW_MARGIN_GRID, current))
    out = [
        "",
        "## 傾きの補正の基準（preprocess.SKEW_MARGIN）",
        "",
        "正解の `skew_deg` は PIL の `Image.rotate` の角度（正 = 反時計回りに傾けた）。"
        "`skew_search` の角度は `cv2.getRotationMatrix2D` に渡す直す角度（正 = 反時計回りに回す）。"
        "直すべき角度は −skew_deg で、前処理が実際に回す角度（倍率が基準以上で、"
        f"{preprocess.MIN_SKEW_DEGREES}°〜{preprocess.MAX_SKEW_DEGREES}° のとき）と比べる。"
        f"残った傾きが {SKEW_TOLERANCE}° 未満なら「合う」。ページ数: {len(samples)}",
        "",
    ]
    out += _table(
        ["倍率の基準", *SKEW_CLASSES.values(), "残った傾きの平均"],
        (
            [
                _value(r.margin, current),
                *(str(r.counts[k]) for k in SKEW_CLASSES),
                f"{r.mean_residual:.2f}°",
            ]
            for r in rows
        ),
    )
    off = [s for s in samples if skew_class(s.needed, applied_skew(s, current)) != "ok"]
    out += ["", f"今の基準（{current:g}）で合わないページ: {len(off)}", ""]
    if off:
        out += _table(
            [
                "ファイル",
                "ページ",
                "正解の傾き",
                "直すべき角度",
                "推定の角度",
                "倍率",
                "回した角度",
                "分類",
            ],
            (
                [
                    s.file,
                    str(s.page),
                    f"{s.truth:+.1f}°",
                    f"{s.needed:+.1f}°",
                    f"{s.angle:+.2f}°",
                    f"{s.ratio:.2f}",
                    f"{applied_skew(s, current):+.2f}°",
                    SKEW_CLASSES[skew_class(s.needed, applied_skew(s, current))],
                ]
                for s in off
            ),
        )
    return out


def write_report(path: Path, generated: str) -> None:
    """表を書く。前の報告に `HAND_MARK` があれば、そこから下（手で書いた節）を残す。"""
    hand = HAND_MARK + _HAND_TEMPLATE
    if path.is_file():
        old = path.read_text(encoding="utf-8")
        if HAND_MARK in old:
            hand = old[old.index(HAND_MARK) :]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(generated + "\n" + hand, encoding="utf-8")


# ---- コマンド ----


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("run_dir", type=Path, help="run_eval.py の結果のフォルダ")
    p.add_argument("--set", required=True, help="評価の組の名前（例: v1）")
    p.add_argument("--sets-dir", type=Path, default=score.SETS_DIR)
    p.add_argument("--products", type=Path, default=PRODUCTS, help="品番マスタの単価（CSV）")
    p.add_argument("--out", type=Path, help="報告（既定: reports/<日本時間の今日>-tuning.md）")
    p.add_argument("--no-skew", action="store_true", help="傾きの補正の表を作らない")
    return p


def main(argv: list[str] | None = None) -> Path:
    p = _parser()
    a = p.parse_args(argv)
    run_dir: Path = a.run_dir
    run: dict[str, Any] = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    set_dir: Path = a.sets_dir / a.set
    if run.get("set") != a.set:
        p.exit(2, f"tune: the run is for set {run.get('set')!r}, not {a.set!r}\n")
    manifest = hashlib.sha256((set_dir / "manifest.json").read_bytes()).hexdigest()
    if run.get("set_manifest_sha256") != manifest:
        p.exit(2, f"tune: set {a.set} manifest.json differs from the one the run used\n")
    run["dir"] = run_dir.name
    results = score.load_results(run_dir)
    tuning = tune(
        score.load_truths(set_dir), results, criteria_of(run, results), load_prices(a.products)
    )
    samples = None if a.no_skew else skew_samples(set_dir)
    out: Path = a.out or score.REPORTS_DIR / f"{datetime.now(TOKYO):%Y-%m-%d}-tuning.md"
    write_report(out, render(tuning, run, samples))
    print(f"report: {out}")
    return out


if __name__ == "__main__":
    main()
