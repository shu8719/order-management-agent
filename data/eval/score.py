"""評価の結果（run_eval.py の `results.jsonl`・`run.json`）を正解 JSON と比べて採点し、報告を書く。

    uv run --project services/backend python data/eval/score.py <run のフォルダ> --set v1

報告は `data/eval/reports/<日本時間の実行日>-<label>.md` と `.json`。数え方は README の
「4. 採点」に書いた規則で固定する（改良のたびに変えない）。要点:

- 読取の値は、人の修正の前・係の確かめ（clean）の後の値（結果の `header`・`lines`）。AI の答え
  そのもの（`extraction_raw`）は採点に使わず、誤りの例に並べるだけ。
- 紙に印字されていない項目（品番の欄が空の行の品番、単価の欄の無い書式の単価）は抽出の採点から
  除き、「印字なし」として別に数える。照合はすべての行で採点する。
- 正解の行と読んだ行は、品名の類似度で順を保つ動的計画法で対応づける（`align`）。
- 失敗・途中で打ち切り・結果なしの注文の項目は、すべて誤りとして数える（分母から消さない）。
"""

import argparse
import hashlib
import json
import math
import re
import statistics
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Literal, cast
from zoneinfo import ZoneInfo

from juhacchu.pipeline.normalize import normalize_code, normalize_name

EVAL = Path(__file__).resolve().parent
SETS_DIR = EVAL / "sets"
REPORTS_DIR = EVAL / "reports"
PRICES = EVAL / "prices.json"
TOKYO = ZoneInfo("Asia/Tokyo")

# 達成目標（設計書3章）
TARGET_EXTRACTION = 0.90
TARGET_MATCHING_TOP3 = 0.95
# 行の対応づけ: 正規化した品名の類似度（1 − 編集距離 / 長いほうの長さ）がこれ未満の組は対応づけない
ALIGN_MIN_SIMILARITY = 0.5
MAX_ERROR_EXAMPLES = 20

HEADER_FIELDS = ("customer_code", "order_number", "requested_date")
LINE_FIELDS = ("raw_name", "raw_code", "quantity", "unit", "unit_price")
FIELD_LABEL = {
    "customer_code": "取引先",
    "order_number": "注文番号",
    "requested_date": "希望納期",
    "raw_name": "品名",
    "raw_code": "品番（読取）",
    "quantity": "数量",
    "unit": "単位",
    "unit_price": "単価",
    "product": "品番（照合）",
}
# 項目を出した段階（その段階が確定しなかった注文では、当たり具合の外）
FIELD_STAGE = {
    "customer_code": "intake",
    "order_number": "extraction",
    "requested_date": "extraction",
    **{f: "extraction" for f in LINE_FIELDS},
    "product": "matching",
}
# 段階 → run.json の `models` の鍵（費用の単価を引くモデル）
STAGE_MODEL_KEY = {
    "intake": "intake",
    "extraction": "extraction",
    "matching": "embedding",
    "reply": "reply",
}
VARIATION_LABEL = {
    "name_abbrev": "品名の略称",
    "name_fullwidth": "品名の全角",
    "name_separator": "型番の区切りの違い",
    "empty_code": "品番の欄が空の行あり",
    "no_code_column": "品番の欄なし",
    "no_price_column": "単価の欄なし",
    "hand_quantity": "手書き風の数量",
    "date_no_year": "年の無い日付",
    "date_wareki": "和暦の日付",
    "noise": "ノイズ",
    "blur": "ぼかし",
    "fade": "かすれ",
}


def _dict(value: object) -> dict[str, Any]:
    """JSON から読んだ値が dict ならそのまま、ほかは空の dict。"""
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def _list(value: object) -> list[Any]:
    return cast(list[Any], value) if isinstance(value, list) else []


# ---- 比べ方 ----

# 品名・単位で同じとみなすハイフンの仲間（NFKC の後）。長音（ー）は品名では文字なので含めない
_NAME_DASHES = re.compile("[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]")


def norm_text(value: object) -> str:
    """品名・単位: NFKC・英字は大文字・空白を1つにまとめて前後を除く（`normalize_name`）、
    `×` を `X` に（型番の M8x30 と M8×30 を同じとみなす）、ハイフンの仲間（長音を除く）を `-` に
    そろえる。行の対応づけの類似度も、この値で測る。"""
    if value is None:
        return ""
    return _NAME_DASHES.sub("-", normalize_name(str(value)).replace("\u00d7", "X"))


def norm_id(value: object) -> str:
    """取引先コード・注文番号・品番: `normalize_code`（NFKC・大文字・空白はすべて除く・
    長音を含むハイフンの仲間を `-` に）。"""
    if value is None:
        return ""
    return normalize_code(str(value))


def _as_date(value: object) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(str(value).strip())
    except ValueError:
        return None


def same(field_name: str, truth: object, got: object) -> bool:
    """1つの項目が正解と同じか。読めなかった（None・空）ものは誤り。"""
    if got is None:
        return False
    if field_name in ("quantity", "unit_price"):
        return isinstance(got, int) and isinstance(truth, int) and got == truth
    if field_name == "requested_date":
        expected = _as_date(truth)
        return expected is not None and _as_date(got) == expected
    if field_name in ("customer_code", "order_number", "raw_code"):
        return norm_id(got) != "" and norm_id(got) == norm_id(truth)
    return norm_text(got) != "" and norm_text(got) == norm_text(truth)


def levenshtein(a: str, b: str) -> int:
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, start=1):
        current = [i]
        for j, cb in enumerate(b, start=1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def similarity(a: object, b: object) -> float:
    """正規化した品名の類似度（0〜1）。どちらかが空なら 0。"""
    x, y = norm_text(a), norm_text(b)
    if not x or not y:
        return 0.0
    return 1.0 - levenshtein(x, y) / max(len(x), len(y))


def align(
    truth_names: Sequence[object],
    got_names: Sequence[object],
    minimum: float = ALIGN_MIN_SIMILARITY,
) -> list[tuple[int, int]]:
    """正解の行と読んだ行を、順を保って対応づける（添字の組 (正解, 読取) の一覧）。

    動的計画法で、対応づけた組の品名の類似度の合計を最大にする（類似度が `minimum` 未満の組は
    使わない）。合計が同じなら、前から順に「対応づける → 正解の行を飛ばす → 読んだ行を飛ばす」の
    順に選ぶ（同じ入力なら必ず同じ結果）。
    """
    n, m = len(truth_names), len(got_names)
    sim = [[similarity(t, g) for g in got_names] for t in truth_names]
    best = [[0.0] * (m + 1) for _ in range(n + 1)]
    move = [[""] * (m + 1) for _ in range(n + 1)]
    for i in range(n, -1, -1):
        for j in range(m, -1, -1):
            options: list[tuple[float, str]] = []
            if i < n and j < m and sim[i][j] >= minimum:
                options.append((sim[i][j] + best[i + 1][j + 1], "pair"))
            if i < n:
                options.append((best[i + 1][j], "skip_truth"))
            if j < m:
                options.append((best[i][j + 1], "skip_got"))
            if options:
                value, step = options[0]
                for v, s in options[1:]:
                    if v > value + 1e-12:
                        value, step = v, s
                best[i][j], move[i][j] = value, step
    pairs: list[tuple[int, int]] = []
    i = j = 0
    while i < n or j < m:
        step = move[i][j]
        if step == "pair":
            pairs.append((i, j))
            i, j = i + 1, j + 1
        elif step == "skip_truth":
            i += 1
        else:
            j += 1
    return pairs


# ---- 止まった理由 → 項目 ----

Scope = Literal["header", "line", "lines", "document"]
Kind = Literal["check", "business"]

# 理由の文の中の項目の呼び名 → 項目
_LABEL_FIELD = {
    "注文番号": "order_number",
    "希望納期": "requested_date",
    "品名": "raw_name",
    "品番": "raw_code",
    "数量": "quantity",
    "単位": "unit",
    "単価": "unit_price",
}


@dataclass(frozen=True)
class ReasonRule:
    """止まった理由の文の型を1つ。`templates` は係のモジュールにある文の断片（差し込み口は `{}`。
    テストが係のモジュールの文字列と突き合わせ、係が理由を足すとテストが落ちる）。"""

    key: str
    pattern: re.Pattern[str]
    scope: Scope  # header: 見出しの項目 / line: N行目 / lines: 明細すべて / document: 書類そのもの
    field: str | None  # None なら文の中の呼び名（label）から、または項目を指さない
    kind: Kind  # check: 項目の確かめ / business: 在庫・設定の止まり（誤りではない）
    label: str
    templates: tuple[str, ...]


def _rule(
    key: str, pattern: str, scope: Scope, fld: str | None, kind: Kind, label: str, *tpl: str
) -> ReasonRule:
    return ReasonRule(key, re.compile(pattern), scope, fld, kind, label, tpl)


_N = r"^(?P<line>\d+)行目"
REASON_RULES: tuple[ReasonRule, ...] = (
    # pipeline/intake.py
    _rule("unknown_customer", r"^取引先を特定できませんでした", "header", "customer_code",
          "check", "受付: 取引先が分からない",
          "取引先を特定できませんでした。取引先を選んでください。"),
    _rule("not_an_order", r"^この書類は.+のようです", "document", None,
          "check", "受付: 注文書以外に見えた",
          "この書類は{}のようです。注文として進めてよいか確かめてください。"),
    _rule("multiple_orders", r"^1つの書類に複数の注文", "document", None,
          "check", "受付: 複数の注文に見えた",
          "1つの書類に複数の注文が入っているようです。分けずに進めてよいか確かめてください。"),
    # pipeline/extraction.py
    _rule("low_confidence_header", r"^(?P<label>注文番号|希望納期)が読み取りにくい", "header",
          None, "check", "読取: 見出しの確信度が低い",
          "{subject}が読み取りにくいため、確かめてください。"),
    _rule("low_confidence_line", _N + r"の(?P<label>品名|品番|数量|単位|単価)が読み取りにくい",
          "line", None, "check", "読取: 明細の確信度が低い", "{}行目の{}"),
    _rule("missing_quantity", _N + r"の数量が読み取れませんでした", "line", "quantity",
          "check", "読取: 数量が読めない",
          "{}行目の数量が読み取れませんでした。数量を入れてください。"),
    _rule("no_lines", r"^明細を読み取れませんでした", "lines", None,
          "check", "読取: 明細が0行", "明細を読み取れませんでした。原本を確かめてください。"),
    # pipeline/matching.py
    _rule("undecided", _N + r"の品番を決めきれませんでした", "line", "product",
          "check", "照合: 品番を決めきれない",
          "{}行目の品番を決めきれませんでした。候補から選んでください。"),
    _rule("quantity_far", _N + r"の数量が、この取引先のいつもの量", "line", "quantity",
          "check", "照合: 数量がいつもと違う",
          "{}行目の数量が、この取引先のいつもの量（平均 {}）より大きく外れています。"
          "確かめてください。"),
    _rule("price_differs", _N + r"の単価が品番マスタ", "line", "unit_price",
          "check", "照合: 単価がマスタと違う",
          "{}行目の単価が品番マスタ（{}円）と違います。確かめてください。"),
    _rule("empty_master", r"^品番マスタに品目がありません", "lines", "product",
          "business", "照合: 品番マスタが空",
          "品番マスタに品目がありません。品番マスタを登録してください。"),
    # pipeline/allocation.py
    _rule("no_product", _N + r"の品番が決まっていません", "line", "product",
          "check", "在庫: 品番が無い",
          "{}行目の品番が決まっていません。品番を選んでください。"),
    _rule("no_quantity", _N + r"の数量がありません", "line", "quantity",
          "check", "在庫: 数量が無い", "{}行目の数量がありません。数量を入れてください。"),
    _rule("no_inventory", _N + r"は在庫情報がありません", "line", None,
          "business", "在庫: 在庫情報なし",
          "{}行目は在庫情報がありません。回答納期を決めてください。"),
    _rule("shortage", _N + r"の.+は在庫が足りません", "line", None,
          "business", "在庫: 在庫が足りない",
          "{}行目の{}は在庫が足りません（必要 {}、引当できる数 {}）。",
          "回答納期を決めてください。",
          "入力済みの回答納期（{}）でよいか確かめてください。"),
    _rule("too_late", _N + r"は製作日数を足すと希望納期に間に合いません", "line", None,
          "business", "在庫: 製作が納期に間に合わない",
          "{}行目は製作日数を足すと希望納期に間に合いません（最短 {}）。"),
    _rule("no_lead_time", _N + r"は製作日数が品番マスタにありません", "line", None,
          "business", "在庫: 製作日数なし",
          "{}行目は製作日数が品番マスタにありません。回答納期を決めてください。"),
)  # fmt: skip


@dataclass(frozen=True)
class ParsedReason:
    text: str
    rule: ReasonRule | None
    line: int | None  # 読んだ行の番号（N行目）
    field: str | None


def parse_reason(text: str) -> ParsedReason:
    for rule in REASON_RULES:
        m = rule.pattern.search(text)
        if m is None:
            continue
        groups = m.groupdict()
        line = int(groups["line"]) if groups.get("line") else None
        label = groups.get("label")
        fld = _LABEL_FIELD[label] if label else rule.field
        return ParsedReason(text, rule, line, fld)
    return ParsedReason(text, None, None, None)


# ---- 注文1件の採点 ----

Category = Literal["reached", "stopped", "failed", "incomplete", "missing"]
_BROKEN: dict[str, str] = {"failed": "失敗", "incomplete": "途中で打ち切り", "missing": "結果なし"}
Key = tuple[int | None, str]  # (正解の行番号、見出しは None, 項目)


@dataclass
class Cell:
    line: int | None  # 正解の行番号（見出しは None）
    field: str
    truth: Any
    got: Any
    correct: bool
    raw: Any = None
    note: str | None = None


@dataclass
class OrderScore:
    file: str
    truth: dict[str, Any]
    result: dict[str, Any] | None
    category: Category
    committed: set[str]
    cells: list[Cell] = field(default_factory=list[Cell])  # 抽出（印字なしは除く）
    products: list[Cell] = field(default_factory=list[Cell])  # 照合の上位1件
    top3: list[bool] = field(default_factory=list[bool])
    code_printed: list[bool] = field(default_factory=list[bool])
    not_printed: set[Key] = field(default_factory=set[Key])
    unprinted_got: set[Key] = field(default_factory=set[Key])  # 紙に無いのに値を出した項目
    extra_lines: list[int] = field(default_factory=list[int])  # 読んだ行の番号
    unaligned: list[int] = field(default_factory=list[int])  # 正解の行番号
    got_to_truth: dict[int, int] = field(default_factory=dict[int, int])

    @property
    def broken(self) -> bool:
        return self.category in _BROKEN

    def in_target(self, stage: str) -> bool:
        """達成目標の分母に入るか: その段階が確定した注文と、失敗・打ち切り・結果なしの注文。
        その段階の前に（確認待ちで）止めた注文は入れない（S5・S7）。"""
        return self.broken or stage in self.committed

    def ext(self) -> tuple[int, int]:
        return sum(c.correct for c in self.cells), len(self.cells)

    def top1(self) -> tuple[int, int]:
        return sum(c.correct for c in self.products), len(self.products)

    def top3_count(self) -> tuple[int, int]:
        return sum(self.top3), len(self.top3)

    def no_touch(self) -> bool:
        return (
            self.category == "reached"
            and all(c.correct for c in self.cells)
            and all(c.correct for c in self.products)
            and not self.extra_lines
        )


def _category(result: dict[str, Any] | None) -> Category:
    if result is None:
        return "missing"
    status = result["final"]["status"]
    if result.get("incomplete") or status not in ("needs_review", "awaiting_approval", "failed"):
        return "incomplete"
    if status == "failed":
        return "failed"
    return "reached" if status == "awaiting_approval" else "stopped"


def _excluded(truth: dict[str, Any], line: dict[str, Any], fld: str) -> bool:
    """紙に印字されていない項目（採点から除く）。"""
    if fld == "raw_code":
        return not line.get("code_printed", True)
    if fld == "unit_price":
        return "no_price_column" in truth.get("variations", []) or line["unit_price"] is None
    return False


def _truth_value(line: dict[str, Any], fld: str) -> Any:
    return line["product_code"] if fld == "raw_code" else line[fld]


def _raw_value(raw: dict[str, Any] | None, line_no: int | None, fld: str) -> Any:
    """AI の答え（clean の前）の値。読んだ行の番号 N は、AI の答えの N 番目の行。"""
    if not raw:
        return None
    try:
        item = raw.get(fld) if line_no is None else _dict(_list(raw["lines"])[line_no - 1]).get(fld)
    except (IndexError, KeyError):
        return None
    return _dict(item).get("value")


def _produced(value: object) -> bool:
    return value is not None and str(value).strip() != ""


def score_order(truth: dict[str, Any], result: dict[str, Any] | None) -> OrderScore:
    category = _category(result)
    committed = {
        r["stage"] for r in (result or {}).get("stage_runs", []) if r["outcome"] == "committed"
    }
    o = OrderScore(truth["file"], truth, result, category, committed)
    t_lines: list[dict[str, Any]] = truth["lines"]
    for ln in t_lines:
        o.code_printed.append(bool(ln.get("code_printed", True)))
        for fld in LINE_FIELDS:
            if _excluded(truth, ln, fld):
                o.not_printed.add((ln["line_no"], fld))
    if o.broken or result is None:
        note = _BROKEN[category]
        o.cells = [Cell(None, f, truth[f], None, False, note=note) for f in HEADER_FIELDS]
        for ln in t_lines:
            o.cells += [
                Cell(ln["line_no"], f, _truth_value(ln, f), None, False, note=note)
                for f in LINE_FIELDS
                if (ln["line_no"], f) not in o.not_printed
            ]
            o.products.append(Cell(ln["line_no"], "product", ln["product_code"], None, False,
                                   note=note))  # fmt: skip
            o.top3.append(False)
        return o

    header: dict[str, Any] = result["header"]
    raw: dict[str, Any] | None = result.get("extraction_raw")
    o.cells = [
        Cell(None, f, truth[f], header.get(f), same(f, truth[f], header.get(f)),
             raw=_raw_value(raw, None, f))
        for f in HEADER_FIELDS
    ]  # fmt: skip
    g_lines: list[dict[str, Any]] = result["lines"]
    pairs = align([ln["raw_name"] for ln in t_lines], [ln["raw_name"] for ln in g_lines])
    by_truth = {ti: gi for ti, gi in pairs}
    o.got_to_truth = {g_lines[gi]["line_no"]: t_lines[ti]["line_no"] for ti, gi in pairs}
    used = {gi for _, gi in pairs}
    o.extra_lines = [ln["line_no"] for gi, ln in enumerate(g_lines) if gi not in used]
    matched = "matching" in committed
    for ti, ln in enumerate(t_lines):
        n = ln["line_no"]
        gi = by_truth.get(ti)
        got = g_lines[gi] if gi is not None else None
        if got is None:
            o.unaligned.append(n)
        for f in LINE_FIELDS:
            if (n, f) in o.not_printed:
                if got is not None and _produced(got.get(f)):
                    o.unprinted_got.add((n, f))
                continue
            expected = _truth_value(ln, f)
            if got is None:
                o.cells.append(Cell(n, f, expected, None, False, note="行の読み落とし"))
                continue
            value = got.get(f)
            o.cells.append(
                Cell(n, f, expected, value, same(f, expected, value),
                     raw=_raw_value(raw, got["line_no"], f))
            )  # fmt: skip
        # 照合: 決めた品番、無ければ候補の1位。上位3件は決めた品番と候補の上位3件
        code = ln["product_code"]
        if not matched or got is None:
            note = "行の読み落とし" if got is None else "照合まで進まず"
            o.products.append(Cell(n, "product", code, None, False, note=note))
            o.top3.append(False)
            continue
        decided: str | None = _dict(got.get("product")).get("code")
        candidates: list[str | None] = [
            _dict(c).get("code") for c in _list(got.get("match_candidates"))
        ][:3]
        top1 = decided if decided is not None else (candidates[0] if candidates else None)
        o.products.append(
            Cell(n, "product", code, top1, top1 is not None and norm_id(top1) == norm_id(code),
                 note=None if decided is not None else "決めずに候補の1位")
        )  # fmt: skip
        o.top3.append(any(c is not None and norm_id(c) == norm_id(code)
                          for c in [decided, *candidates]))  # fmt: skip
    return o


# ---- 確認の基準の当たり具合 ----


@dataclass(frozen=True)
class Targets:
    """止まった理由1つが指す項目。"""

    keys: set[Key]  # 指した（正解の行の）項目。印字の無い項目は入れない
    extra_line: bool  # 余分に読んだ行への指摘（当たりとみなす）
    # 数えない指摘: 印字の無い項目（not_printed）・紙に無いのに出した値（unprinted_value）
    skipped: Literal["not_printed", "unprinted_value"] | None = None


def reason_targets(o: OrderScore, p: ParsedReason) -> Targets:
    """理由（`parse_reason` で読んだもの）を、正解の（行・項目）に読み替える。理由の N行目は
    読んだ行の番号なので、行の対応づけ（`got_to_truth`）で正解の行に直す。tune.py も使う。"""
    if p.rule is None:
        return Targets(set(), False)
    if p.rule.scope == "header" and p.field is not None:
        return Targets({(None, p.field)}, False)
    if p.rule.scope == "line" and p.line is not None and p.field is not None:
        n = o.got_to_truth.get(p.line)
        if n is None:
            return Targets(set(), p.line in o.extra_lines)
        if (n, p.field) in o.unprinted_got:
            return Targets(set(), False, "unprinted_value")
        if (n, p.field) in o.not_printed:
            return Targets(set(), False, "not_printed")
        return Targets({(n, p.field)}, False)
    if p.rule.scope == "lines":
        fields = (p.field,) if p.field else LINE_FIELDS
        return Targets(
            {
                (ln["line_no"], f)
                for ln in o.truth["lines"]
                for f in fields
                if (ln["line_no"], f) not in o.not_printed
            },
            False,
        )
    # document: 書類の種類・注文の数は、評価の組ではいつも「注文1件」なので外れ
    return Targets(set(), False)


def _flag_stats(orders: Sequence[OrderScore]) -> dict[str, Any]:
    by_field = {f: {"errors": 0, "notified": 0} for f in FIELD_STAGE}
    by_reason: dict[str, dict[str, int]] = {}
    business: Counter[str] = Counter()
    unmapped: list[str] = []
    not_printed_flags = 0
    unprinted_value_flags = 0
    unreached = 0
    silent_reached = 0
    silent_reached_orders = 0
    for o in orders:
        if o.broken:
            continue
        errors: set[Key] = set()
        for c in [*o.cells, *o.products]:
            if c.correct:
                continue
            if FIELD_STAGE[c.field] in o.committed:
                errors.add((c.line, c.field))
            else:
                unreached += 1
        notified: set[Key] = set()
        reasons = _list(_dict(o.result).get("review_reasons")) if o.category == "stopped" else []
        for text in map(str, reasons):
            p = parse_reason(text)
            if p.rule is None:
                unmapped.append(text)
                continue
            if p.rule.kind == "business":
                business[p.rule.label] += 1
                continue
            t = reason_targets(o, p)
            if t.skipped == "unprinted_value":
                unprinted_value_flags += 1  # 紙に無いのに出した値への指摘
                continue
            if t.skipped == "not_printed":
                not_printed_flags += 1
                continue
            hit = t.extra_line or bool(t.keys & errors)  # 余分に読んだ行への指摘は当たり
            notified |= t.keys & errors
            row = by_reason.setdefault(p.rule.label, {"flags": 0, "hits": 0})
            row["flags"] += 1
            row["hits"] += hit
        for _, f in errors:
            by_field[f]["errors"] += 1
        for _, f in notified:
            by_field[f]["notified"] += 1
        if o.category == "reached" and errors:
            silent_reached += len(errors)
            silent_reached_orders += 1
    return {
        "recall": {
            "correct": sum(v["notified"] for v in by_field.values()),
            "total": sum(v["errors"] for v in by_field.values()),
        },
        "precision": {
            "correct": sum(v["hits"] for v in by_reason.values()),
            "total": sum(v["flags"] for v in by_reason.values()),
        },
        "by_field": by_field,
        "by_reason": by_reason,
        "business": dict(business),
        "unmapped": unmapped,
        "not_printed_flags": not_printed_flags,
        "unprinted_value_flags": unprinted_value_flags,
        "unreached_errors": unreached,
        "silent_to_approval": {"errors": silent_reached, "orders": silent_reached_orders},
    }


# ---- 時間と費用 ----


def unit_prices(table: Mapping[str, Any], model: str | None) -> tuple[float, float] | None:
    """`prices.json` のモデルの (入力, 出力) の 100万トークンあたりの単価。載っていない・確かめて
    いない（`unverified`）・値が null なら None（報告では「不明」）。"""
    if model is None:
        return None
    entry = _dict(_dict(table.get("models")).get(model))
    if not entry or entry.get("unverified"):
        return None
    price_in, price_out = entry.get("input_per_1m"), entry.get("output_per_1m")
    if price_in is None or price_out is None:
        return None
    return float(price_in), float(price_out)


def _priced_model(
    table: Mapping[str, Any], model: str | None, configured: str | None
) -> str | None:
    """単価を引くモデル: 記録されたモデル（`stage_runs.model`）が単価表にあればそれ、無ければ
    その段階の設定のモデル（応答の model は版付きの名前のことがあるため）。"""
    if model is not None and unit_prices(table, model) is not None:
        return model
    return configured


def _cost(
    input_tokens: int | None, output_tokens: int | None, price: tuple[float, float] | None
) -> float | None:
    if price is None or input_tokens is None or output_tokens is None:
        return None
    return (input_tokens * price[0] + output_tokens * price[1]) / 1e6


def _cost_stats(
    results: Sequence[dict[str, Any]], run: Mapping[str, Any], table: Mapping[str, Any]
) -> dict[str, Any]:
    models: Mapping[str, str] = run.get("models") or {}
    rows: dict[str, dict[str, Any]] = {}
    # runner は失敗した試行に model もトークン数も書かない。AI の段階のその試行は費用に入らない
    # ので、件数だけ数えて報告に出す（実際の費用はこの分だけ多い可能性がある）
    unrecorded: Counter[str] = Counter()
    for r in results:
        for s in r.get("stage_runs", []):
            if (
                s["stage"] in STAGE_MODEL_KEY
                and s.get("error_class") is not None
                and s.get("input_tokens") is None
            ):
                unrecorded[s["stage"]] += 1
                continue
            if s.get("model") is None and s.get("input_tokens") is None:
                continue  # AI を使わない段階（在庫係）や、呼ぶ前に落ちた試行
            stage = s["stage"]
            row = rows.setdefault(
                stage,
                {"stage": stage, "models": set(), "runs": 0, "input_tokens": 0,
                 "output_tokens": 0, "cost": 0.0, "unknown_runs": 0, "unknown_tokens": 0},
            )  # fmt: skip
            model = _priced_model(table, s.get("model"), models.get(STAGE_MODEL_KEY.get(stage, "")))
            row["models"].add(model)
            row["runs"] += 1
            row["input_tokens"] += s.get("input_tokens") or 0
            row["unknown_tokens"] += s.get("input_tokens") is None
            row["output_tokens"] += s.get("output_tokens") or 0
            cost = _cost(s.get("input_tokens"), s.get("output_tokens"), unit_prices(table, model))
            if cost is None:
                row["unknown_runs"] += 1
            else:
                row["cost"] += cost
    stages: list[dict[str, Any]] = []
    for stage in STAGE_MODEL_KEY:
        if stage not in rows:
            continue
        row = rows[stage]
        row["models"] = sorted(m or "?" for m in row["models"])
        row["unrecorded_failed"] = unrecorded[stage]
        if row["unknown_runs"]:
            row["cost"] = None
        stages.append(row)
    master = _dict(run.get("master_embedding"))
    master_model = _priced_model(table, master.get("model"), models.get("embedding"))
    master_cost = _cost(master.get("input_tokens"), 0, unit_prices(table, master_model))
    costs = [r["cost"] for r in stages] + [master_cost]
    total = None if any(c is None for c in costs) else sum(c for c in costs if c is not None)
    orders = len(results)
    priced = {
        m: {k: table["models"][m].get(k) for k in ("source", "as_of", "note")}
        for m in sorted({m for r in stages for m in r["models"]} | {master_model or "?"})
        if m in (table.get("models") or {})
    }
    return {
        "currency": table.get("currency"),
        "stages": stages,
        "master_embedding": {
            "model": master_model,
            "input_tokens": master.get("input_tokens"),
            "cost": master_cost,
        },
        "total": total,
        "per_order": total / orders if total is not None and orders else None,
        "unrecorded_failed": sum(unrecorded.values()),
        "unrecorded_failed_by_stage": dict(unrecorded),
        "prices": priced,
    }


def _p90(values: Sequence[float]) -> float:
    """90%点（最も近い順位: 小さい順に並べて ceil(0.9 n) 番目）。"""
    ordered = sorted(values)
    return ordered[max(0, math.ceil(0.9 * len(ordered)) - 1)]


def _time_stats(results: Sequence[dict[str, Any]]) -> dict[str, Any]:
    elapsed = [float(r["elapsed_ms"]) for r in results if r.get("elapsed_ms") is not None]
    by_stage: dict[str, list[float]] = defaultdict(list)
    for r in results:
        for s in r.get("stage_runs", []):
            if s["outcome"] == "committed" and s.get("duration_ms") is not None:
                by_stage[s["stage"]].append(float(s["duration_ms"]))
    return {
        "orders": len(elapsed),
        "mean_ms": statistics.fmean(elapsed) if elapsed else None,
        "median_ms": statistics.median(elapsed) if elapsed else None,
        "p90_ms": _p90(elapsed) if elapsed else None,
        "stage_mean_ms": {
            s: statistics.fmean(v)
            for s, v in sorted(by_stage.items(), key=lambda x: _stage_i(x[0]))
        },
    }


def _stage_i(stage: str) -> int:
    order = ["intake", "extraction", "matching", "allocation", "reply", "done"]
    return order.index(stage) if stage in order else len(order)


# ---- まとめ ----


def _frac(correct: int, total: int) -> dict[str, int]:
    return {"correct": correct, "total": total}


def _sum(pairs: Iterable[tuple[int, int]]) -> dict[str, int]:
    c = t = 0
    for a, b in pairs:
        c, t = c + a, t + b
    return _frac(c, t)


def _variation_keys(truth: Mapping[str, Any]) -> list[str]:
    keys: list[str] = []
    for v in truth.get("variations", []):
        if v.startswith("template:"):
            continue  # 書式ごとの内訳で出す
        if v.startswith("skew:"):
            deg = min(abs(float(v.split(":", 1)[1])), 3.999)
            keys.append(f"傾き {int(deg)}〜{int(deg) + 1}°")
        else:
            keys.append(v)
    return keys


def _breakdown(
    orders: Sequence[OrderScore], key_of: Callable[[OrderScore], list[str]]
) -> list[dict[str, Any]]:
    groups: dict[str, list[OrderScore]] = defaultdict(list)
    for o in orders:
        for k in key_of(o):
            groups[k].append(o)
    return [
        {
            "key": k,
            "orders": len(g),
            "extraction": _sum(o.ext() for o in g if o.in_target("extraction")),
            "top1": _sum(o.top1() for o in g if o.in_target("matching")),
            "top3": _sum(o.top3_count() for o in g if o.in_target("matching")),
            "reached": _frac(sum(o.category == "reached" for o in g), len(g)),
        }
        for k, g in sorted(groups.items())
    ]


def _error_examples(orders: Sequence[OrderScore]) -> tuple[list[dict[str, Any]], int]:
    """誤った項目の例を、項目を順に回して拾う（見出し → 明細 → 照合の順）。

    同じ項目の中では、まだ例に出ていない注文の誤りを先に（注文の順）。1つの項目や1件の注文の
    誤りで例が埋まらないように。
    """
    queues: dict[str, list[tuple[str, Cell]]] = {f: [] for f in FIELD_LABEL}
    for o in orders:
        for c in [*o.cells, *o.products]:
            if not c.correct:
                queues[c.field].append((o.file, c))
    total = sum(len(q) for q in queues.values())
    picked: list[dict[str, Any]] = []
    used: set[str] = set()
    while len(picked) < MAX_ERROR_EXAMPLES and any(queues.values()):
        for q in queues.values():
            if not q or len(picked) >= MAX_ERROR_EXAMPLES:
                continue
            i = next((k for k, (file, _) in enumerate(q) if file not in used), 0)
            file, c = q.pop(i)
            used.add(file)
            picked.append(
                {"file": file, "line": c.line, "field": c.field, "truth": c.truth,
                 "got": c.got, "raw": c.raw, "note": c.note}
            )  # fmt: skip
    return picked, total


def score(
    truths: Sequence[dict[str, Any]],
    results: Sequence[dict[str, Any]],
    run: Mapping[str, Any],
    prices: Mapping[str, Any],
) -> dict[str, Any]:
    """正解（組の全件）と結果を比べた報告（JSON にそのまま書ける dict）。"""
    by_file = {r["file"]: r for r in results}
    orders = [
        score_order(t, by_file.get(t["file"])) for t in sorted(truths, key=lambda t: t["file"])
    ]
    # 達成目標の分母（S7・S5）: その段階が確定した注文と、失敗・打ち切り・結果なしの注文
    ext_orders = [o for o in orders if o.in_target("extraction")]
    mat_orders = [o for o in orders if o.in_target("matching")]
    cells = [c for o in ext_orders for c in o.cells]
    by_field = {
        f: _frac(sum(c.correct for c in cells if c.field == f), sum(c.field == f for c in cells))
        for f in (*HEADER_FIELDS, *LINE_FIELDS)
    }
    not_printed = Counter(f for o in orders for _, f in o.not_printed)
    unprinted = Counter(f for o in orders for _, f in o.unprinted_got)
    ext_total = _sum(o.ext() for o in ext_orders)
    extraction: dict[str, Any] = {
        **ext_total,
        "all": _sum(o.ext() for o in orders),
        "excluded_orders": len(orders) - len(ext_orders),
        "by_field": by_field,
        "not_printed": {f: not_printed[f] for f in LINE_FIELDS if not_printed[f]},
        "unprinted_values": {f: unprinted[f] for f in LINE_FIELDS if unprinted[f]},
        "extra_lines": sum(len(o.extra_lines) for o in orders),
        "unaligned_truth_lines": sum(len(o.unaligned) for o in orders),
    }

    def printed(flag: bool) -> dict[str, Any]:
        top1 = [
            c.correct
            for o in mat_orders
            for c, p in zip(o.products, o.code_printed, strict=True)
            if p == flag
        ]
        top3 = [
            h for o in mat_orders for h, p in zip(o.top3, o.code_printed, strict=True) if p == flag
        ]
        return {"top1": _frac(sum(top1), len(top1)),
                "top3": _frac(sum(top3), len(top3))}  # fmt: skip

    left_out = [o for o in orders if not o.in_target("matching")]
    matching = {
        "top1": _sum(o.top1() for o in mat_orders),
        "top3": _sum(o.top3_count() for o in mat_orders),
        "all": {
            "top1": _sum(o.top1() for o in orders),
            "top3": _sum(o.top3_count() for o in orders),
        },
        "excluded": {"orders": len(left_out), "lines": sum(len(o.products) for o in left_out)},
        "by_code_printed": {"printed": printed(True), "not_printed": printed(False)},
    }
    reason_orders: Counter[str] = Counter()
    for o in orders:
        if o.category == "stopped" and o.result is not None:
            labels = {
                (p.rule.label if p.rule else "（型の分からない理由）")
                for p in map(parse_reason, o.result.get("review_reasons", []))
            }
            reason_orders.update(labels)
    flow = {
        "orders": len(orders),
        "reached": _frac(sum(o.category == "reached" for o in orders), len(orders)),
        "by_final": dict(
            sorted(
                Counter(
                    f"{o.result['final']['stage']}/{o.result['final']['status']}"
                    for o in orders
                    if o.result is not None
                ).items()
            )
        ),
        "stop_reasons": dict(reason_orders.most_common()),
        "failed": [
            {
                "file": o.file,
                "stage": _dict(_dict(o.result).get("failure")).get("stage")
                or _dict(_dict(o.result).get("final")).get("stage"),
                "error_class": _dict(_dict(o.result).get("failure")).get("error_class"),
            }
            for o in orders
            if o.category == "failed"
        ],
        "incomplete": [
            {"file": o.file, "final": _dict(o.result).get("final")}
            for o in orders
            if o.category == "incomplete"
        ],
        "missing": [o.file for o in orders if o.category == "missing"],
        "unknown_results": sorted(set(by_file) - {t["file"] for t in truths}),
        "run_counts_incomplete": _dict(run.get("counts")).get("incomplete"),
    }
    targets: list[dict[str, Any]] = [
        {
            "key": "extraction",
            "label": "項目単位の抽出正解率",
            "target": TARGET_EXTRACTION,
            **ext_total,
            "all": extraction["all"],
        },
        {
            "key": "matching_top3",
            "label": "品番照合の正解率（上位3件以内）",
            "target": TARGET_MATCHING_TOP3,
            **matching["top3"],
            "all": matching["all"]["top3"],
        },
    ]
    for t in targets:
        t["met"] = bool(t["total"]) and t["correct"] / t["total"] >= t["target"]
    errors, error_total = _error_examples(orders)
    present = [by_file[t["file"]] for t in truths if t["file"] in by_file]
    return {
        "run": {
            k: run.get(k)
            for k in (
                "dir",
                "set",
                "label",
                "llm",
                "project",
                "models",
                "locations",
                "prompt_versions",
                "review_criteria",
                "manage_inventory",
                "git",
                "workers",
                "max_task_attempts",
                "started_at",
                "finished_at",
                "set_manifest_sha256",
            )
        },  # fmt: skip
        "targets": targets,
        "extraction": extraction,
        "matching": matching,
        "flow": flow,
        "no_touch": _frac(sum(o.no_touch() for o in orders), len(orders)),
        "flags": _flag_stats(orders),
        "time": _time_stats(present),
        "cost": _cost_stats(present, run, prices),
        "breakdowns": {
            "customer": _breakdown(orders, lambda o: [str(o.truth["customer_code"])]),
            "template": _breakdown(orders, lambda o: [str(o.truth.get("template") or "?")]),
            "variation": _breakdown(orders, lambda o: _variation_keys(o.truth)),
        },
        "errors": errors,
        "error_total": error_total,
        "orders": [
            {
                "file": o.file,
                "customer_code": o.truth["customer_code"],
                "template": o.truth.get("template"),
                "category": o.category,
                "final": (o.result or {}).get("final"),
                "extraction": _frac(*o.ext()),
                "top1": _frac(*o.top1()),
                "top3": _frac(*o.top3_count()),
                "extra_lines": o.extra_lines,
                "unaligned_truth_lines": o.unaligned,
                "review_reasons": (o.result or {}).get("review_reasons", []),
            }
            for o in orders
        ],
    }


# ---- Markdown ----


def _pct(frac: Mapping[str, int]) -> str:
    c, t = frac["correct"], frac["total"]
    if not t:
        return f"—（{c}/{t}）"
    return f"{c / t * 100:.1f}%（{c}/{t}）"


def _money(value: float | None, currency: str | None) -> str:
    if value is None:
        return "不明"
    return f"{value:.4f} {currency or ''}".rstrip()


def _ms(value: float | None) -> str:
    return "—" if value is None else f"{value / 1000:.1f}秒"


def _cell_text(value: Any) -> str:
    if value is None:
        return "（なし）"
    return str(value).replace("|", "\\|").replace("\n", " ")


def _table(head: Sequence[str], rows: Iterable[Sequence[str]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    body = ["| " + " | ".join(r) + " |" for r in rows]
    return out + (body or ["| " + " | ".join(["（なし）", *[""] * (len(head) - 1)]) + " |"])


def _breakdown_table(
    rows: Sequence[Mapping[str, Any]], label: Callable[[str], str] = str
) -> list[str]:
    return _table(
        ["", "注文", "抽出", "照合 上位1件", "照合 上位3件", "最終承認待ち"],
        (
            [
                label(r["key"]),
                str(r["orders"]),
                _pct(r["extraction"]),
                _pct(r["top1"]),
                _pct(r["top3"]),
                _pct(r["reached"]),
            ]
            for r in rows
        ),
    )


def _variation_label(key: str) -> str:
    return f"{key}（{VARIATION_LABEL[key]}）" if key in VARIATION_LABEL else key


ALL_LABEL = "通し（取り込みから、すべての注文）"


def render(report: Mapping[str, Any]) -> str:
    run = report["run"]
    ext, mat, flow, flags = (report[k] for k in ("extraction", "matching", "flow", "flags"))
    git = _dict(run.get("git"))
    out: list[str] = [f"# 評価の報告: {run.get('set')} / {run.get('label')}", ""]
    if run.get("llm") == "canned":
        out += [
            "> 決まった応答（canned）で流した回。結果の形を確かめる用で、正解率には意味がない。",
            "",
        ]
    out += [
        f"- 結果のフォルダ: `{run.get('dir')}`、AI: {run.get('llm')}"
        f"（project: {run.get('project') or '—'}）、スレッド数: {run.get('workers')}",
        f"- モデル: {json.dumps(run.get('models'), ensure_ascii=False)}",
        f"- プロンプトの版: {json.dumps(run.get('prompt_versions'), ensure_ascii=False)}",
        f"- 確認の基準: {json.dumps(run.get('review_criteria'), ensure_ascii=False)}",
        f"- コード: {git.get('commit')}" + ("（未 commit の変更あり）" if git.get("dirty") else ""),
        f"- 流した時刻: {run.get('started_at')} 〜 {run.get('finished_at')}",
        "",
        "## 達成目標との比較",
        "",
    ]
    out += _table(
        ["指標", "目標", "結果", "達成", ALL_LABEL],
        (
            [t["label"], f"{t['target'] * 100:.0f}%以上", _pct(t), "達成" if t["met"] else "未達",
             _pct(t["all"])]
            for t in report["targets"]
        ),
    )  # fmt: skip
    out += [
        "",
        "結果の分母は、その段階（抽出は読取、照合は照合）が確定した注文と、失敗・途中で打ち切り・"
        "結果なしの注文。その段階の前に確認待ちで止めた注文は除く（人が直してから先へ進むため）。"
        f"{ALL_LABEL}は、止めた注文も含めて組のすべてを分母にした値。",
        "",
        "## 指標",
        "",
        "### 項目単位の抽出正解率",
        "",
        f"- 目標の分母: {_pct(ext)}（受付で止めたので除いた注文: {ext['excluded_orders']}件）",
        f"- {ALL_LABEL}: {_pct(ext['all'])}",
        "",
        "項目ごと（目標の分母）:",
        "",
    ]
    out += _table(
        ["項目", "正解率"],
        ([FIELD_LABEL[f], _pct(v)] for f, v in ext["by_field"].items()),
    )
    not_printed = "、".join(f"{FIELD_LABEL[f]} {n}" for f, n in ext["not_printed"].items()) or "0"
    unprinted = (
        "、".join(f"{FIELD_LABEL[f]} {n}" for f, n in ext["unprinted_values"].items()) or "0"
    )
    out += [
        "",
        f"- 印字なし（採点から除いた項目）: {not_printed}",
        f"- 紙に無い値を出した（印字なしの項目に値を出した。採点には入れない）: {unprinted}",
        f"- 読み落とした行（正解の行に対応する行が無い）: {ext['unaligned_truth_lines']}",
        f"- 余分に読んだ行: {ext['extra_lines']}",
        "",
        "### 品番照合の正解率",
        "",
    ]
    bp, all_ = mat["by_code_printed"], mat["all"]
    out += _table(
        ["対象の行", "上位1件", "上位3件以内"],
        [
            ["目標の分母（照合が確定した注文＋失敗・打ち切り・結果なしの注文の行）",
             _pct(mat["top1"]), _pct(mat["top3"])],
            [f"{ALL_LABEL}の行", _pct(all_["top1"]), _pct(all_["top3"])],
            ["目標の分母のうち品番の印字あり", _pct(bp["printed"]["top1"]),
             _pct(bp["printed"]["top3"])],
            ["目標の分母のうち品番の印字なし", _pct(bp["not_printed"]["top1"]),
             _pct(bp["not_printed"]["top3"])],
        ],
    )  # fmt: skip
    out += [
        "",
        f"照合の前に確認待ちで止めたので目標の分母から除いた: {mat['excluded']['orders']}件の注文"
        f"（{mat['excluded']['lines']}行）",
    ]
    out += [
        "",
        "### 途中で止まらずに最終承認待ちまで進んだ割合",
        "",
        f"{_pct(flow['reached'])}",
        "",
        "止まった段階と状態:",
        "",
    ]
    out += _table(["段階/状態", "注文"], ([k, str(v)] for k, v in flow["by_final"].items()))
    out += ["", "止まった理由（その理由で止まった注文の数）:", ""]
    out += _table(["理由", "注文"], ([k, str(v)] for k, v in flow["stop_reasons"].items()))
    out += ["", f"失敗（failed）: {len(flow['failed'])}件"]
    out += [f"- {f['file']}: {f['stage']}（{f['error_class']}）" for f in flow["failed"]]
    out += ["", f"途中で打ち切り（採点では失敗と同じ扱い）: {len(flow['incomplete'])}件"]
    out += [f"- {i['file']}: {i['final']}" for i in flow["incomplete"]]
    out += ["", f"結果なし（採点では失敗と同じ扱い）: {len(flow['missing'])}件"]
    out += [f"- {m}" for m in flow["missing"]]
    if flow["unknown_results"]:
        out += ["", f"組に無いファイルの結果: {len(flow['unknown_results'])}件（採点しない）"]
        out += [f"- {u}" for u in flow["unknown_results"]]
    out += [
        "",
        "### 無修正承認率の見込み",
        "",
        f"{_pct(report['no_touch'])}"
        "（最終承認待ちまで進み、見出し・明細の全項目と品番が正解と一致し、余分な行が無い注文）",
        "",
        "## 内訳",
        "",
        "### 取引先ごと",
        "",
    ]
    out += _breakdown_table(report["breakdowns"]["customer"])
    out += ["", "### 書式ごと", ""]
    out += _breakdown_table(report["breakdowns"]["template"])
    out += [
        "",
        "### ゆらぎごと",
        "",
        "1件の注文は、掛かったゆらぎのすべてに数える。抽出・照合は、どの内訳も目標と同じ分母。",
        "",
    ]
    out += _breakdown_table(
        report["breakdowns"]["variation"],
        _variation_label,
    )
    out += [
        "",
        "## 確認の基準の当たり具合",
        "",
        f"- 誤りのうち、止まった理由で知らされたもの（見逃しの少なさ）: {_pct(flags['recall'])}",
        f"- 止まった理由のうち、実際に誤りがあったもの: {_pct(flags['precision'])}",
        f"- 誤りのまま最終承認待ちまで進んだ: {flags['silent_to_approval']['errors']}項目"
        f"（{flags['silent_to_approval']['orders']}件の注文）",
        f"- その段階まで進まなかったので数えない誤り: {flags['unreached_errors']}",
        f"- 印字の無い項目への指摘（数えない）: {flags['not_printed_flags']}",
        f"- 紙に無い値を出した項目への指摘（数えない）: {flags['unprinted_value_flags']}",
        "",
        "項目ごと:",
        "",
    ]
    out += _table(
        ["項目", "誤り", "知らされた", "見逃しの少なさ"],
        (
            [FIELD_LABEL[f], str(v["errors"]), str(v["notified"]),
             _pct(_frac(v["notified"], v["errors"]))]
            for f, v in flags["by_field"].items()
        ),
    )  # fmt: skip
    out += ["", "理由ごと:", ""]
    out += _table(
        ["理由", "指摘", "誤りがあった", "当たりの割合"],
        (
            [k, str(v["flags"]), str(v["hits"]), _pct(_frac(v["hits"], v["flags"]))]
            for k, v in flags["by_reason"].items()
        ),
    )
    out += ["", "業務の止まり（在庫など。誤りではないので数えない）:", ""]
    out += _table(["理由", "指摘"], ([k, str(v)] for k, v in flags["business"].items()))
    if flags["unmapped"]:
        out += [
            "",
            f"型の分からない理由（score.py の REASON_RULES に無い）: {len(flags['unmapped'])}",
        ]
        out += [f"- {u}" for u in flags["unmapped"][:10]]
    time, cost = report["time"], report["cost"]
    cur = cost["currency"]
    out += [
        "",
        "## 処理時間と費用",
        "",
        f"1件あたりの処理時間（取り込みから止まるまで、{time['orders']}件）: "
        f"平均 {_ms(time['mean_ms'])}、"
        f"中央値 {_ms(time['median_ms'])}、90%点 {_ms(time['p90_ms'])}",
        "",
    ]
    out += _table(
        ["段階", "平均の所要時間"],
        ([s, _ms(v)] for s, v in time["stage_mean_ms"].items()),
    )
    out += [
        "",
        "費用（`stage_runs` に記録されたトークン数 × `prices.json` の単価）:",
        "",
    ]
    # トークン数の無い（null の）試行がある段階の入力トークンは、合計が分からないので「不明」
    rows = [
        [s["stage"], ", ".join(s["models"]), str(s["runs"]),
         "不明" if s.get("unknown_tokens") else f"{s['input_tokens']:,}",
         f"{s['output_tokens']:,}", _money(s["cost"], cur)]
        for s in cost["stages"]
    ]  # fmt: skip
    me = cost["master_embedding"]
    rows.append(
        ["品番マスタの埋め込み（1回だけ）", str(me["model"]), "—",
         "不明" if me["input_tokens"] is None else f"{me['input_tokens']:,}", "0",
         _money(me["cost"], cur)]
    )  # fmt: skip
    out += _table(["段階", "モデル", "試行", "入力トークン", "出力トークン", "費用"], rows)
    out += [
        "",
        f"- 合計: {_money(cost['total'], cur)}、1件あたり: {_money(cost['per_order'], cur)}",
        f"- トークン数の記録が無い失敗した試行: {cost['unrecorded_failed']}"
        "（費用に含まれない。実際より少ない可能性）",
    ]
    unknown = [s["stage"] for s in cost["stages"] if s["cost"] is None]
    if unknown or me["cost"] is None:
        out.append(
            "- 「不明」: 単価を確かめていない（`prices.json` の値が null）、単価表に無い、"
            "またはトークン数が記録されていない試行がある"
        )
    for m, p in cost["prices"].items():
        out.append(f"- 単価の出典（{m}）: {p.get('source')}（{p.get('as_of')} 時点）")
    out += [
        "",
        "## 誤りの例",
        "",
        f"誤った項目 {report['error_total']}件のうち最大{MAX_ERROR_EXAMPLES}件（項目を順に回し、"
        "同じ注文はなるべく重ねない）。「AIの答え」は読取の係が確かめる前の値"
        "（`extraction_raw`。読取が出さない取引先と照合の品番は —）。",
        "",
    ]
    out += _table(
        ["注文", "行", "項目", "正解", "読取・照合の値", "AIの答え", "備考"],
        (
            [e["file"], "見出し" if e["line"] is None else str(e["line"]),
             FIELD_LABEL[e["field"]], _cell_text(e["truth"]), _cell_text(e["got"]),
             "—" if FIELD_STAGE[e["field"]] != "extraction" else _cell_text(e["raw"]),
             e["note"] or ""]
            for e in report["errors"]
        ),
    )  # fmt: skip
    out += ["", "## 数え方", ""]
    out += [f"- {line}" for line in RULES_TEXT]
    return "\n".join(out) + "\n"


RULES_TEXT = (
    "抽出: 見出し3項目（取引先＝受付が決めた取引先、注文番号、希望納期）と、明細ごとの5項目"
    "（品名、品番＝読取が読んだ品番、数量、単位、単価）。値は人の修正の前・読取の係の確かめの後"
    "（結果の header・lines）。",
    "目標の分母（抽出）: 読取が確定した注文と、失敗・途中で打ち切り・結果なしの注文。"
    "受付で確認待ちに止めた注文（取引先が分からない等）は除く。通しの値は、組のすべての注文を分母にする。",
    "紙に印字されていない項目（品番の欄が空の行の品番、単価の欄の無い書式の単価）は抽出から除き、"
    "「印字なし」として別に数える。その項目に値を出したものは「紙に無い値を出した」として別に数える。",
    "比べ方: 品名・単位は NFKC・英字の大小を区別しない・空白を1つにまとめて前後を除く・"
    "× と x を同じとみなす・ハイフンの仲間（長音は除く）を同じとみなす。取引先・注文番号・品番は"
    " normalize_code（空白はすべて除き、長音を含むハイフンの仲間を同じとみなす）。数量・単価は"
    "整数の一致、希望納期は日付の一致。読めなかった値は誤り。",
    f"行の対応づけ: 品名の類似度（上の比べ方の後の 1 − 編集距離 / 長いほうの長さ）で順を保つ"
    f"動的計画法。類似度が {ALIGN_MIN_SIMILARITY} 未満の組は対応づけない（品名が空で返った行は、"
    "必ず読み落とし＋余分な行になる）。対応の無い正解の行の項目は誤り、余分に読んだ行は別に数える。",
    "照合: 正解の行ごとに、決めた品番（無ければ候補の1位）が正解か（上位1件）、決めた品番と候補の"
    "上位3件に正解があるか（上位3件以内）。目標の分母は、照合が確定した注文の行と、失敗・途中で"
    "打ち切り・結果なしの注文のすべての行（照合の前に確認待ちで止めた注文の行は除く）。読み落とした"
    "行は誤り。通しの値は組のすべての行を分母にする（照合まで進まなかった行は誤り）。",
    "失敗・途中で打ち切り・結果なしの注文は、その注文の項目と品番をすべて誤りとして数える。",
    "無修正承認率の見込み: 最終承認待ちまで進み、全項目と品番が正しく、余分な行の無い注文の割合。",
    "確認の基準の当たり具合: 止まった理由の文を（行・項目）に読み替える"
    "（score.py の REASON_RULES）。"
    "見逃しの少なさ＝知らされた誤り / 誤り（その項目を出す段階まで進んだ注文、失敗を除く）。"
    "当たりの割合＝誤りのあった指摘 / 指摘。在庫・設定の理由は業務の止まりとして別に数える。"
    "余分に読んだ行への指摘は当たり。書類の種類・複数の注文への指摘は、組がすべて注文1件なので外れ。"
    "印字の無い項目への指摘と、紙に無い値を出した項目への指摘は、別に数える。",
    "処理時間: 取り込みを始めてから止まるまでの実時間（90%点は最も近い順位）。費用: stage_runs に"
    "記録されたトークン数 × prices.json の単価＋品番マスタの埋め込み1回。失敗した試行は runner が"
    "トークン数を書かないので費用に入らず、件数だけ出す（費用は実際より少ない可能性がある）。",
)


# ---- コマンド ----


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_truths(set_dir: Path) -> list[dict[str, Any]]:
    return [
        json.loads(p.read_text(encoding="utf-8"))
        for p in sorted((set_dir / "files").glob("*.json"))
    ]


def load_results(run_dir: Path) -> list[dict[str, Any]]:
    text = (run_dir / "results.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def _report_paths(reports_dir: Path, run: Mapping[str, Any], run_dir: Path) -> tuple[Path, Path]:
    started = datetime.fromisoformat(str(run["started_at"])).astimezone(TOKYO)
    base = f"{started:%Y-%m-%d}-{run.get('label') or run_dir.name}"
    for n in range(1, 1000):
        stem = base if n == 1 else f"{base}-{n}"
        md, js = reports_dir / f"{stem}.md", reports_dir / f"{stem}.json"
        if not js.exists():
            return md, js
        existing = json.loads(js.read_text(encoding="utf-8"))
        if existing.get("run", {}).get("dir") == run_dir.name:
            return md, js  # 同じ回を採点し直す: 上書き
    raise RuntimeError("could not name the report")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("run_dir", type=Path, help="run_eval.py の結果のフォルダ")
    p.add_argument("--set", required=True, help="評価の組の名前（例: v1）")
    p.add_argument("--sets-dir", type=Path, default=SETS_DIR)
    p.add_argument("--reports-dir", type=Path, default=REPORTS_DIR)
    p.add_argument("--prices", type=Path, default=PRICES)
    return p


def main(argv: list[str] | None = None) -> tuple[Path, Path]:
    p = _parser()
    a = p.parse_args(argv)
    run_dir: Path = a.run_dir
    run: dict[str, Any] = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    set_dir: Path = a.sets_dir / a.set
    if run.get("set") != a.set:
        p.exit(2, f"score: the run is for set {run.get('set')!r}, not {a.set!r}\n")
    if run.get("set_manifest_sha256") != _sha256(set_dir / "manifest.json"):
        p.exit(2, f"score: set {a.set} manifest.json differs from the one the run used\n")
    prices: dict[str, Any] = (
        json.loads(a.prices.read_text(encoding="utf-8")) if a.prices.is_file() else {}
    )
    run["dir"] = run_dir.name
    report = score(load_truths(set_dir), load_results(run_dir), run, prices)
    report["prices_file"] = {"as_of": prices.get("as_of"), "note": prices.get("note")}
    a.reports_dir.mkdir(parents=True, exist_ok=True)
    md_path, json_path = _report_paths(a.reports_dir, run, run_dir)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    md_path.write_text(render(report), encoding="utf-8")
    print(f"report: {md_path}")
    return md_path, json_path


if __name__ == "__main__":
    sys.exit(0 if main() else 1)
