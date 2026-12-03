"""ダミー注文書の生成（data/dummy/generate.py）が作る正解データの形を確かめる。

生成器はパッケージの外（data/dummy/）にあるので、`data/dummy` を sys.path に足して
`import generate` で読む（pyproject の pyright extraPaths にも同じ場所を入れてある）。
日本語フォントはテストに持ち込まず、Pillow の既定の書体で描く（字は出なくてよい）。
"""

import csv
import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from pypdf import PdfReader

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "data" / "dummy"))

import generate  # noqa: E402  (sys.path を足してから読む)

SAMPLES = REPO / "data" / "samples"


def _codes(name: str) -> set[str]:
    with (SAMPLES / name).open(encoding="utf-8", newline="") as f:
        return {row["code"] for row in csv.DictReader(f)}


def _truths(out: Path) -> list[dict[str, Any]]:
    return [json.loads(p.read_text(encoding="utf-8")) for p in sorted(out.glob("*.json"))]


def test_same_seed_same_output(tmp_path: Path) -> None:
    generate.generate(count=4, seed=7, out=tmp_path / "a", font=None, hand_font=None)
    generate.generate(count=4, seed=7, out=tmp_path / "b", font=None, hand_font=None)
    assert _truths(tmp_path / "a") == _truths(tmp_path / "b")
    assert len(_truths(tmp_path / "a")) == 4
    generate.generate(count=4, seed=8, out=tmp_path / "c", font=None, hand_font=None)
    assert _truths(tmp_path / "a") != _truths(tmp_path / "c")


def test_truth_matches_masters(tmp_path: Path) -> None:
    generate.generate(count=12, seed=1, out=tmp_path, font=None, hand_font=None)
    customers, products = _codes("customers.csv"), _codes("products.csv")
    for t in _truths(tmp_path):
        assert set(t) == {
            "file",
            "customer_code",
            "order_number",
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
            }
            assert ln["product_code"] in products
            assert ln["quantity"] > 0


def test_page_and_line_counts_in_range(tmp_path: Path) -> None:
    generate.generate(count=25, seed=3, out=tmp_path, font=None, hand_font=None)
    seen_layouts: set[str] = set()
    for t in _truths(tmp_path):
        assert 1 <= len(t["lines"]) <= 12
        assert 1 <= len(PdfReader(tmp_path / t["file"]).pages) <= 3
        seen_layouts |= {v for v in t["variations"] if v.startswith("template:")}
    assert len(seen_layouts) >= 3


def test_no_real_contact_info() -> None:
    for i in range(30):
        order = generate.build_order(seed=5, index=i)
        assert re.fullmatch(r"\d{2,4}-0000-\d{4}", order.phone)
        assert order.email.endswith(".example.com")


def test_unknown_template_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(KeyError):
        generate.generate(count=1, seed=1, out=tmp_path, font=None, hand_font=None, template="nope")
