"""ダミー注文書の生成（data/dummy/generate.py）が作る正解データの形を確かめる。

生成器はパッケージの外（data/dummy/）にあるので、`data/dummy` を sys.path に足して
`import generate` で読む（pyproject の pyright extraPaths にも同じ場所を入れてある）。
日本語フォントはテストに持ち込まず、Pillow の既定の書体で描く（字は出なくてよい）。
"""

import csv
import json
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from pypdf import PdfReader

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "data" / "dummy"))

import generate  # noqa: E402  (sys.path を足してから読む)

SAMPLES = REPO / "data" / "samples"
ISSUE_FROM = date(2026, 11, 16)  # 決まった結果を比べるテストは、発行日の起点を固定する


def _codes(name: str) -> set[str]:
    with (SAMPLES / name).open(encoding="utf-8", newline="") as f:
        return {row["code"] for row in csv.DictReader(f)}


def _truths(out: Path) -> list[dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(out.glob("*.json"))]


def test_same_seed_same_output(tmp_path: Path) -> None:
    generate.generate(
        count=4, seed=7, out=tmp_path / "a", font=None, hand_font=None, issue_from=ISSUE_FROM
    )
    generate.generate(
        count=4, seed=7, out=tmp_path / "b", font=None, hand_font=None, issue_from=ISSUE_FROM
    )
    assert _truths(tmp_path / "a") == _truths(tmp_path / "b")
    for pdf in sorted((tmp_path / "a").glob("*.pdf")):
        assert pdf.read_bytes() == (tmp_path / "b" / pdf.name).read_bytes()
    assert len(_truths(tmp_path / "a")) == 4
    generate.generate(
        count=4, seed=8, out=tmp_path / "c", font=None, hand_font=None, issue_from=ISSUE_FROM
    )
    assert _truths(tmp_path / "a") != _truths(tmp_path / "c")


def test_truth_matches_masters(tmp_path: Path) -> None:
    generate.generate(
        count=12, seed=1, out=tmp_path, font=None, hand_font=None, issue_from=ISSUE_FROM
    )
    customers, products = _codes("customers.csv"), _codes("products.csv")
    for t in _truths(tmp_path):
        assert set(t) == {
            "file",
            "customer_code",
            "order_number",
            "issue_date",
            "requested_date",
            "lines",
            "variations",
        }
        assert t["customer_code"] in customers
        assert (tmp_path / t["file"]).is_file()
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", t["requested_date"])
        assert [ln["line_no"] for ln in t["lines"]] == list(range(1, len(t["lines"]) + 1))
        for ln in t["lines"]:
            assert set(ln) == {
                "line_no",
                "product_code",
                "raw_name",
                "quantity",
                "unit",
                "unit_price",
                "code_printed",
            }
            assert isinstance(ln["code_printed"], bool)
            assert ln["product_code"] in products
            assert ln["quantity"] > 0


def test_page_and_line_counts_in_range(tmp_path: Path) -> None:
    generate.generate(
        count=25, seed=3, out=tmp_path, font=None, hand_font=None, issue_from=ISSUE_FROM
    )
    seen_layouts: set[str] = set()
    for t in _truths(tmp_path):
        assert 1 <= len(t["lines"]) <= 12
        assert 1 <= len(PdfReader(tmp_path / t["file"]).pages) <= 3
        seen_layouts |= {v for v in t["variations"] if v.startswith("template:")}
    assert len(seen_layouts) >= 3


def test_no_real_contact_info() -> None:
    for i in range(30):
        order = generate.build_order(seed=5, index=i, issue_from=ISSUE_FROM)
        assert re.fullmatch(r"\d{2,4}-0000-\d{4}", order.phone)
        assert order.email.endswith(".example.com")


def test_unknown_template_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(KeyError):
        generate.generate(
            count=1,
            seed=1,
            out=tmp_path,
            font=None,
            hand_font=None,
            template="nope",
            issue_from=ISSUE_FROM,
        )


def test_requested_date_recoverable_from_issue_date(tmp_path: Path) -> None:
    """年の無い日付は「発行日以降の、最も近いその月日」で本当の日付に戻せる。"""
    generate.generate(
        count=60, seed=11, out=tmp_path, font=None, hand_font=None, issue_from=ISSUE_FROM
    )
    yearless = 0
    for t in _truths(tmp_path):
        issue = date.fromisoformat(t["issue_date"])
        wanted = date.fromisoformat(t["requested_date"])
        assert wanted >= issue
        if "date_no_year" in t["variations"]:
            yearless += 1
            nearest = date(issue.year, wanted.month, wanted.day)
            if nearest < issue:
                nearest = date(issue.year + 1, wanted.month, wanted.day)
            assert nearest == wanted
    assert yearless > 0


def test_code_printed_matches_empty_code_variation(tmp_path: Path) -> None:
    generate.generate(
        count=30, seed=2, out=tmp_path, font=None, hand_font=None, issue_from=ISSUE_FROM
    )
    for t in _truths(tmp_path):
        has_empty = any(not ln["code_printed"] for ln in t["lines"])
        assert has_empty == ("empty_code" in t["variations"])


def test_order_numbers_differ_across_seeds(tmp_path: Path) -> None:
    generate.generate(
        count=30, seed=1, out=tmp_path / "a", font=None, hand_font=None, issue_from=ISSUE_FROM
    )
    generate.generate(
        count=30, seed=2, out=tmp_path / "b", font=None, hand_font=None, issue_from=ISSUE_FROM
    )
    a = {t["order_number"] for t in _truths(tmp_path / "a")}
    b = {t["order_number"] for t in _truths(tmp_path / "b")}
    assert len(a) == 30 and not a & b


def test_issue_dates_fall_in_a_window_from_issue_from(tmp_path: Path) -> None:
    """発行日は `issue_from` から始まる40日の幅に入る（同じ seed でも起点を変えれば日付が動く）。"""
    start = date(2027, 3, 1)
    truths = generate.generate(
        count=40, seed=4, out=tmp_path / "a", font=None, hand_font=None, issue_from=start
    )
    issued = [date.fromisoformat(t["issue_date"]) for t in truths]
    assert all(start <= d < start + timedelta(days=40) for d in issued)
    assert min(issued) < start + timedelta(days=10)  # 幅の前のほうにも散る
    shifted = generate.generate(
        count=40,
        seed=4,
        out=tmp_path / "b",
        font=None,
        hand_font=None,
        issue_from=start + timedelta(days=7),
    )
    assert [date.fromisoformat(t["issue_date"]) for t in shifted] == [
        d + timedelta(days=7) for d in issued
    ]


def test_issue_from_option_defaults_to_today_in_tokyo() -> None:
    args = generate.parse_args(["--font", "x.ttf"])
    today = datetime.now(ZoneInfo("Asia/Tokyo")).date()
    assert args.issue_from in (today, today - timedelta(days=1))  # 日付の変わり目に走っても通す
    assert generate.parse_args(["--font", "x.ttf", "--issue-from", "2027-01-05"]).issue_from == (
        date(2027, 1, 5)
    )
