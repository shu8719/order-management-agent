"""読み誤りへの守り（段5 Task 5。`juhacchu/pipeline/guards.py`）を、段4で記録した結果に
当てて試算する。

本物の Gemini は呼ばない。記録した読取の答え（`results.jsonl` の `extraction_raw`）に、本番と同じ
関数を当てるだけ。手がかり（その取引先の確定した注文）は、同じ組の同じ取引先の**ほかの注文**を
「人が確定した」とみなして作る（1件ずつ抜いて、残りを手がかりにする）。確定した注文の値は正解の
注文番号・正解の単価の有無（人が承認した記録は正解と同じとみなす）。

- 新しい順 = 発行日の新しい順（同じ日はファイル名の新しい順）。受注番号（重複の知らせに出る）は
  ファイル名の連番。
- 守りは本番と同じく、取引先が決まっているとき（正解の取引先）にだけ当てる。
- 読取の答えが 64KB を超えて切り詰められたもの（`truncated`）は、後ろの明細が落ちて単価の守りが
  誤って働くので、試算から外して数だけ出す。読取が確定していない注文（`extraction_raw` が無い）も
  外す。
- 数えるもの（注文番号の守り = 形・重複のどちらかが働いたら止める）:
  誤報 = 読んだ注文番号が正しい（`normalize_code` で一致）のに止めた、
  捕まえた = 注文番号が誤っていて止めた、見逃し = 誤っていて止めなかった。
  単価の列の守りは、誤報 = 正解に単価があるのが無い注文に止めた（紙に単価が無いのは正しい読み）、
  捕まえた = 正解に単価があるのに全明細の単価が空で止めた。
- 決まり（`MIN_HISTORY`・`MAX_SHAPES`）を変えた表は、本番の定数に触れず、関数の引数で変える。

使い方:
    uv run --project services/backend python data/eval/guards.py \\
        --runs data/eval/runs/<round1> data/eval/runs/<holdout-round1>
"""

import argparse
import hashlib
import json
import re
import sys
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))

import score  # noqa: E402  (結果と正解の読み込み・正規化は採点と同じ)

from juhacchu.pipeline import guards  # noqa: E402
from juhacchu.pipeline.extraction import ExtractionOutput, clean  # noqa: E402
from juhacchu.pipeline.normalize import normalize_code  # noqa: E402

HAND_MARK = "<!-- ここから下は手で書く節（guards.py は作り直しても残す） -->"
_HAND_TEMPLATE = "\n\n## 決めたこと\n\n（未記入）\n"
MIN_HISTORIES = (2, 3, 4)
MAX_SHAPES_GRID = (1, 2, 3)


@dataclass
class NumberSim:
    correct: int = 0
    misread: int = 0
    false_alarms: int = 0
    caught: int = 0
    missed: int = 0
    skipped_truncated: int = 0
    skipped_unread: int = 0
    shape_false_alarms: int = 0
    duplicate_false_alarms: int = 0
    false_alarm_files: list[str] = field(default_factory=lambda: [])
    caught_files: list[str] = field(default_factory=lambda: [])
    missed_files: list[str] = field(default_factory=lambda: [])
    # 例（ファイル, 読んだ番号, 正解の番号, 理由の型）
    examples: list[tuple[str, str, str, str]] = field(default_factory=lambda: [])


@dataclass
class PriceSim:
    evaluated: int = 0
    false_alarms: int = 0
    caught: int = 0
    missed: int = 0
    false_alarm_files: list[str] = field(default_factory=lambda: [])
    caught_files: list[str] = field(default_factory=lambda: [])


@dataclass
class SimResult:
    order_number: NumberSim
    price: PriceSim


@dataclass
class Row:
    min_history: int
    max_shapes: int
    false_alarms: int = 0
    caught: int = 0
    missed: int = 0
    price_false_alarms: int = 0
    price_caught: int = 0


def _had_price(t: Mapping[str, Any]) -> bool:
    return any(line.get("unit_price") is not None for line in t["lines"])


def _receipt_no(t: Mapping[str, Any], fallback: int) -> int:
    m = re.search(r"(\d+)", str(t["file"]))
    return int(m.group(1)) if m else fallback


def _newest_first(truths: Iterable[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return sorted(truths, key=lambda t: (t["issue_date"], t["file"]), reverse=True)


def simulate(
    truths: Sequence[Mapping[str, Any]],
    results: Sequence[Mapping[str, Any]],
    *,
    min_history: int = guards.MIN_HISTORY,
    max_shapes: int = guards.MAX_SHAPES,
) -> SimResult:
    by_file = {str(r["file"]): r for r in results}
    by_customer: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for t in _newest_first(truths):
        by_customer[t["customer_code"]].append(t)
    num, price = NumberSim(), PriceSim()
    for t in _newest_first(truths):
        others = [o for o in by_customer[t["customer_code"]] if o["file"] != t["file"]]
        raw = (by_file.get(str(t["file"])) or {}).get("extraction_raw")
        if not isinstance(raw, dict):
            num.skipped_unread += 1
            continue
        if raw.get("truncated"):  # type: ignore[reportUnknownMemberType]
            num.skipped_truncated += 1
            continue
        try:
            cleaned = clean(ExtractionOutput.model_validate(raw), 0.0)
        except ValueError:
            num.skipped_unread += 1
            continue
        _count_number(num, t, cleaned.order_number, others, min_history, max_shapes)
        _count_price(price, t, [ln.unit_price for ln in cleaned.lines], others, min_history)
    return SimResult(num, price)


def _count_number(
    num: NumberSim,
    t: Mapping[str, Any],
    read: str | None,
    others: Sequence[Mapping[str, Any]],
    min_history: int,
    max_shapes: int,
) -> None:
    confirmed = [str(o["order_number"]) for o in others]
    existing = [(str(o["order_number"]), _receipt_no(o, i)) for i, o in enumerate(others, 1)]
    shape = guards.order_number_reasons(
        read, confirmed, min_history=min_history, max_shapes=max_shapes
    )
    duplicate = guards.duplicate_order_number_reasons(read, existing)
    stopped = bool(shape or duplicate)
    correct = normalize_code(read or "") == normalize_code(str(t["order_number"]))
    file = str(t["file"])
    if correct:
        num.correct += 1
        if stopped:
            num.false_alarms += 1
            num.shape_false_alarms += bool(shape)
            num.duplicate_false_alarms += bool(duplicate)
            num.false_alarm_files.append(file)
            num.examples.append((file, read or "", str(t["order_number"]), _kind(shape, duplicate)))
    else:
        num.misread += 1
        if stopped:
            num.caught += 1
            num.caught_files.append(file)
            num.examples.append((file, read or "", str(t["order_number"]), _kind(shape, duplicate)))
        else:
            num.missed += 1
            num.missed_files.append(file)


def _kind(shape: Sequence[str], duplicate: Sequence[str]) -> str:
    return "+".join(n for n, r in (("形", shape), ("重複", duplicate)) if r)


def _count_price(
    price: PriceSim,
    t: Mapping[str, Any],
    prices: Sequence[int | None],
    others: Sequence[Mapping[str, Any]],
    min_history: int,
) -> None:
    price.evaluated += 1
    stopped = bool(
        guards.price_column_reasons(
            prices, [_had_price(o) for o in others], min_history=min_history
        )
    )
    file = str(t["file"])
    if stopped and not _had_price(t):
        price.false_alarms += 1
        price.false_alarm_files.append(file)
    elif stopped:
        price.caught += 1
        price.caught_files.append(file)
    elif _had_price(t) and not any(p is not None for p in prices):
        price.missed += 1


def threshold_table(
    truths: Sequence[Mapping[str, Any]],
    results: Sequence[Mapping[str, Any]],
    *,
    min_histories: Iterable[int] = MIN_HISTORIES,
    max_shapes: Iterable[int] = MAX_SHAPES_GRID,
) -> list[Row]:
    shapes = tuple(max_shapes)
    rows: list[Row] = []
    for h in min_histories:
        for s in shapes:
            r = simulate(truths, results, min_history=h, max_shapes=s)
            rows.append(
                Row(
                    h,
                    s,
                    r.order_number.false_alarms,
                    r.order_number.caught,
                    r.order_number.missed,
                    r.price.false_alarms,
                    r.price.caught,
                )
            )
    return rows


def pool_rows(tables: Iterable[Sequence[Row]]) -> list[Row]:
    pooled: dict[tuple[int, int], Row] = {}
    for table in tables:
        for r in table:
            p = pooled.setdefault((r.min_history, r.max_shapes), Row(r.min_history, r.max_shapes))
            p.false_alarms += r.false_alarms
            p.caught += r.caught
            p.missed += r.missed
            p.price_false_alarms += r.price_false_alarms
            p.price_caught += r.price_caught
    return list(pooled.values())


# ---- 報告 ----


@dataclass
class RunSim:
    name: str
    set_name: str
    orders: int
    result: SimResult
    rows: list[Row]


def _md(head: Sequence[str], rows: Iterable[Sequence[object]]) -> list[str]:
    out = ["| " + " | ".join(head) + " |", "|" + "|".join("---" for _ in head) + "|"]
    out += ["| " + " | ".join(str(c) for c in r) + " |" for r in rows]
    return out


def _total(runs: Sequence[RunSim]) -> NumberSim:
    t = NumberSim()
    for r in runs:
        n = r.result.order_number
        for f in (
            "correct",
            "misread",
            "false_alarms",
            "caught",
            "missed",
            "skipped_truncated",
            "skipped_unread",
        ):
            setattr(t, f, getattr(t, f) + getattr(n, f))
    return t


def render(runs: Sequence[RunSim]) -> str:
    cur = (guards.MIN_HISTORY, guards.MAX_SHAPES)
    lines = [
        "# 読み誤りへの守りの試算（段5 Task 6）",
        "",
        "段4で記録した本物の Gemini の読取（`extraction_raw`）に、段5 Task 5 の守り"
        "（`pipeline/guards.py`）を当てて試算した。Gemini は呼んでいない。"
        "手がかりは、同じ組の同じ取引先のほかの注文を確定したとみなして作る"
        "（1件ずつ抜く。正解の注文番号・単価の有無。新しい順 = 発行日の新しい順）。",
        "",
        f"現在の決まり: {cur[0]}件以上・{cur[1]}種類以下。",
        "",
        "## 結果（現在の決まり）",
        "",
    ]
    lines += _md(
        [
            "回",
            "組",
            "注文",
            "外した（切り詰め/読取なし）",
            "番号が正しい",
            "番号が誤り",
            "誤報",
            "捕まえた",
            "見逃し",
            "単価の守りの誤報",
            "単価の守りで捕まえた",
        ],
        [
            (
                r.name,
                r.set_name,
                r.orders,
                f"{r.result.order_number.skipped_truncated}/{r.result.order_number.skipped_unread}",
                r.result.order_number.correct,
                r.result.order_number.misread,
                r.result.order_number.false_alarms,
                r.result.order_number.caught,
                r.result.order_number.missed,
                r.result.price.false_alarms,
                r.result.price.caught,
            )
            for r in runs
        ],
    )
    t = _total(runs)
    lines += [
        "",
        f"合計: 注文番号が正しい {t.correct} 件のうち誤報 {t.false_alarms} 件、"
        f"誤っていた {t.misread} 件のうち捕まえた {t.caught} 件・見逃し {t.missed} 件。"
        f"切り詰めで外したのは {t.skipped_truncated} 件、読取が確定せず外したのは "
        f"{t.skipped_unread} 件。",
        "",
        "## 例（誤報と捕まえたもの）",
        "",
    ]
    ex = [(r.name, e) for r in runs for e in r.result.order_number.examples]
    lines += _md(
        ["回", "ファイル", "読んだ番号", "正解の番号", "働いた守り", "区分"],
        [
            (
                n,
                e[0],
                f"`{e[1]}`",
                f"`{e[2]}`",
                e[3],
                "誤報" if normalize_code(e[1]) == normalize_code(e[2]) else "捕まえた",
            )
            for n, e in ex
        ]
        or [("-", "-", "-", "-", "-", "-")],
    )
    pooled = pool_rows(r.rows for r in runs)
    lines += [
        "",
        "## 決まりを変えた表（2つの組の合計）",
        "",
        "同じ記録に、決まりだけ変えて当てた（本番の定数は変えていない）。"
        "手がかりは最大でも組の同じ取引先の他の注文なので、v1 は4件、holdout は1件しかない。"
        "現在の決まりに印（◎）。",
        "",
    ]
    lines += _md(
        [
            "確定した注文の下限",
            "形の種類の上限",
            "誤報",
            "捕まえた",
            "見逃し",
            "単価の守りの誤報",
            "単価の守りで捕まえた",
            "",
        ],
        [
            (
                r.min_history,
                r.max_shapes,
                r.false_alarms,
                r.caught,
                r.missed,
                r.price_false_alarms,
                r.price_caught,
                "◎" if (r.min_history, r.max_shapes) == cur else "",
            )
            for r in pooled
        ],
    )
    lines += [
        "",
        "## 数え方",
        "",
        "- 正しい = 読んだ注文番号が正解と `normalize_code` で一致。"
        "守りは読んだ文字列そのものに当てる。",
        "- 注文番号の守りが「止めた」= 形の守りか重複の守りのどちらかが理由を出した。",
        "- 重複の守りの誤報 = 読んだ番号が、同じ取引先のほかの注文の正解の番号と同じ"
        "（組の注文番号は一意なので、正しく読めていれば起きない）。",
        "- 手がかりは正解の値で作るので、手がかりに読み誤りは混ざらない"
        "（本番の確定した注文は人が承認したもの）。",
    ]
    return "\n".join(lines) + "\n"


def write_report(path: Path, generated: str) -> None:
    hand = HAND_MARK + _HAND_TEMPLATE
    if path.is_file():
        old = path.read_text(encoding="utf-8")
        if HAND_MARK in old:
            hand = old[old.index(HAND_MARK) :]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(generated + "\n" + hand, encoding="utf-8")


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument(
        "--runs", nargs="+", type=Path, required=True, help="run_eval.py の結果のフォルダ"
    )
    p.add_argument("--sets-dir", type=Path, default=score.SETS_DIR)
    p.add_argument("--out", type=Path, help="報告（既定: reports/<日本時間の今日>-guards.md）")
    return p


def main(argv: list[str] | None = None) -> Path:
    p = _parser()
    a = p.parse_args(argv)
    runs: list[RunSim] = []
    for run_dir in a.runs:
        run: dict[str, Any] = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
        set_dir: Path = a.sets_dir / str(run["set"])
        manifest = hashlib.sha256((set_dir / "manifest.json").read_bytes()).hexdigest()
        if run.get("set_manifest_sha256") != manifest:
            p.exit(2, f"guards: set {run['set']} manifest.json differs from the one the run used\n")
        truths = score.load_truths(set_dir)
        results = score.load_results(run_dir)
        runs.append(
            RunSim(
                run_dir.name,
                str(run["set"]),
                len(results),
                simulate(truths, results),
                threshold_table(truths, results),
            )
        )
    out: Path = a.out or score.REPORTS_DIR / f"{datetime.now(score.TOKYO):%Y-%m-%d}-guards.md"
    write_report(out, render(runs))
    print(f"report: {out}")
    return out


if __name__ == "__main__":
    main()
