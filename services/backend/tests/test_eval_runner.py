"""評価の組（data/eval/make_set.py）と、手元で流す実行器（data/eval/run_eval.py）を確かめる。

スクリプトはパッケージの外（data/eval/）にあるので、`data/eval` を sys.path に足して読む
（pyproject の pyright extraPaths にも同じ場所を入れてある）。DB は testcontainers の
PostgreSQL、AI は決まった応答（`--llm canned`）。組は Pillow の既定の書体で描いた3枚。
"""

import json
import sys
from datetime import UTC, date, datetime, time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "data" / "eval"))

import make_set  # noqa: E402  (sys.path を足してから読む)
import run_eval  # noqa: E402

TOKYO = ZoneInfo("Asia/Tokyo")
SMALL = make_set.SetConfig(seed=7, count=3, issue_from=date(2026, 11, 2), per_customer=1)
STOPPED = {"needs_review", "awaiting_approval", "failed"}


@pytest.fixture(scope="module")
def sets_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    sets = tmp_path_factory.mktemp("sets")
    make_set.build(SMALL, set_dir=sets / "small", font=None)
    return sets


def _run(sets: Path, runs: Path, db_urls: dict[str, str], *extra: str) -> Path:
    return run_eval.main(
        [
            "--set",
            "small",
            "--sets-dir",
            str(sets),
            "--runs-dir",
            str(runs),
            "--llm",
            "canned",
            "--workers",
            "2",
            "--app-db-url",
            db_urls["juhacchu_app"],
            "--operator-db-url",
            db_urls["juhacchu_operator"],
            *extra,
        ]
    )


def _results(run_dir: Path) -> list[dict[str, Any]]:
    lines = (run_dir / "results.jsonl").read_text(encoding="utf-8").splitlines()
    return sorted((json.loads(x) for x in lines), key=lambda r: r["file"])


def _truths(sets: Path) -> dict[str, dict[str, Any]]:
    files = sets / "small" / "files"
    return {
        t["file"]: t
        for t in (json.loads(p.read_text(encoding="utf-8")) for p in files.glob("*.json"))
    }


# ---- 手元の DB だけ ----


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://u:p@db.example.com:5432/juhacchu",
        "postgresql+psycopg://u:p@10.0.0.5/juhacchu",
        "postgresql+psycopg://u:p@/juhacchu?host=/cloudsql/proj:asia-northeast1:db",
        "postgresql+psycopg://u:p@localhost/juhacchu?host=db.example.com",
    ],
)
def test_require_local_refuses_other_hosts(url: str) -> None:
    with pytest.raises(run_eval.NotLocalDatabase):
        run_eval.require_local(url)


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+psycopg://u:p@localhost:5432/juhacchu",
        "postgresql+psycopg://u:p@127.0.0.1:5432/juhacchu",
        "postgresql+psycopg://u:p@[::1]:5432/juhacchu",
    ],
)
def test_require_local_accepts_localhost(url: str) -> None:
    run_eval.require_local(url)


@pytest.mark.parametrize("which", ["app", "operator"])
def test_refuses_non_local_database(
    which: str,
    sets_dir: Path,
    tmp_path: Path,
    db_urls: dict[str, str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """接続先が手元でなければ、DB にもつながず、何も書かずに断る。"""

    def no_engine(url: str) -> None:
        raise AssertionError("must not connect")

    monkeypatch.setattr(run_eval, "make_engine", no_engine)
    remote = "postgresql+psycopg://juhacchu_app:pw@db.example.com:5432/juhacchu"
    urls = dict(db_urls)
    urls["juhacchu_app" if which == "app" else "juhacchu_operator"] = remote
    with pytest.raises(SystemExit) as exc:
        _run(sets_dir, tmp_path / "runs", urls)
    assert exc.value.code != 0
    assert not (tmp_path / "runs").exists()


# ---- 会社は回ごとに新しく ----


def test_each_run_uses_a_fresh_tenant(
    sets_dir: Path, tmp_path: Path, db_urls: dict[str, str]
) -> None:
    first = _run(sets_dir, tmp_path / "runs", db_urls)
    second = _run(sets_dir, tmp_path / "runs", db_urls)
    assert first != second
    runs = [json.loads((d / "run.json").read_text(encoding="utf-8")) for d in (first, second)]
    assert runs[0]["tenant"]["id"] != runs[1]["tenant"]["id"]
    for run, run_dir in zip(runs, (first, second), strict=True):
        assert run["tenant"]["name"].startswith("評価 small ")
        assert run["counts"]["orders"] == 3
        results = _results(run_dir)
        assert [r["file"] for r in results] == [
            "order-0001.pdf",
            "order-0002.pdf",
            "order-0003.pdf",
        ]
        # 2回目も二重取り込みで止まらず、全件が段階を進む
        assert all(r["receipt_no"] in (1, 2, 3) for r in results)
        assert all(len(r["stage_runs"]) >= 2 for r in results)


def test_ingest_uses_issue_date_as_received(
    sets_dir: Path, tmp_path: Path, db_urls: dict[str, str]
) -> None:
    run_dir = _run(sets_dir, tmp_path / "runs", db_urls)
    truths = _truths(sets_dir)
    for r in _results(run_dir):
        issue = date.fromisoformat(truths[r["file"]]["issue_date"])
        expected = datetime.combine(issue, time(9), tzinfo=TOKYO).astimezone(UTC)
        assert datetime.fromisoformat(r["received_at"]) == expected
        extraction = [s for s in r["stage_runs"] if s["stage"] == "extraction"]
        assert extraction, r["status_path"]
        assert extraction[-1]["input"]["received_date"] == issue.isoformat()


def test_results_have_status_path_lines_and_stage_runs(
    sets_dir: Path, tmp_path: Path, db_urls: dict[str, str]
) -> None:
    run_dir = _run(sets_dir, tmp_path / "runs", db_urls, "--label", "shape")
    assert run_dir.name.endswith("-shape")
    results = _results(run_dir)
    assert len(results) == 3
    for r in results:
        path = r["status_path"]
        assert (path[0]["stage"], path[0]["status"]) == ("intake", "queued")
        assert (path[-1]["stage"], path[-1]["status"]) == (
            r["final"]["stage"],
            r["final"]["status"],
        )
        assert r["final"]["status"] in STOPPED
        assert all(set(p) == {"stage", "status", "at"} for p in path)
        assert isinstance(r["review_reasons"], list)
        assert r["failure"] is None
        assert r["elapsed_ms"] >= 0
        # 決まった応答: 取引先 C001、見本の3行
        assert r["header"]["customer_code"] == "C001"
        assert r["header"]["order_number"] == "KK-2026-1203-01"
        assert r["header"]["requested_date"] == "2026-12-18"
        assert set(r["header"]["header_confidence"]) == {"order_number", "requested_date"}
        assert [ln["line_no"] for ln in r["lines"]] == [1, 2, 3]
        first = r["lines"][0]
        assert set(first) == {
            "line_no",
            "raw_name",
            "raw_code",
            "quantity",
            "unit",
            "unit_price",
            "confidence",
            "product",
            "match_candidates",
            "allocation_outcome",
            "reply_date",
        }
        assert first["raw_code"] == "P-1001"
        assert first["product"]["code"] == "P-1001"
        assert first["confidence"]["quantity"] == pytest.approx(0.95)
        assert r["extraction_output"] == {"line_count": 3, "threshold": 0.85}
        stages = [s["stage"] for s in r["stage_runs"]]
        assert stages[:3] == ["intake", "extraction", "matching"]
        for s in r["stage_runs"]:
            assert set(s) == {
                "stage",
                "attempt",
                "outcome",
                "model",
                "input_tokens",
                "output_tokens",
                "duration_ms",
                "input",
                "output",
                "error_class",
            }
        assert r["stage_runs"][0]["model"] == "canned"
    run = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    assert run["set"] == "small"
    assert run["llm"] == "canned"
    assert run["label"] == "shape"
    assert set(run["models"]) == {"intake", "extraction", "reply", "embedding"}
    assert set(run["locations"]) == {"llm", "embedding"}
    assert run["review_criteria"] == {
        "extraction_confidence_min": 0.85,
        "quantity_ratio_max": 5.0,
        "match_similarity_min": 0.5,
    }
    assert run["manage_inventory"] is True
    assert set(run["git"]) == {"commit", "dirty"}
    assert run["started_at"] <= run["finished_at"]
    assert run["counts"]["orders"] == 3
    assert sum(run["counts"]["by_status"].values()) == 3
    assert run["master_embedding"]["model"] == "canned"


def test_failure_keeps_only_the_error_class() -> None:
    assert run_eval.error_class("LlmOutputError: response does not match X") == "LlmOutputError"
    assert run_eval.error_class("TimeoutError: ") == "TimeoutError"
    assert run_eval.error_class("attempt cap exceeded") == "attempt cap exceeded"
    assert run_eval.error_class(None) is None


# ---- 評価の組 ----


def test_set_assigns_customers_evenly(tmp_path: Path) -> None:
    config = make_set.SetConfig(seed=3, count=4, issue_from=date(2026, 11, 2), per_customer=2)
    make_set.build(config, set_dir=tmp_path / "s", font=None)
    files = tmp_path / "s" / "files"
    codes = [
        json.loads(p.read_text(encoding="utf-8"))["customer_code"]
        for p in sorted(files.glob("*.json"))
    ]
    assert sorted(codes) == ["C001", "C001", "C002", "C002"]


def test_v1_settings_are_fixed() -> None:
    v1 = make_set.SETS["v1"]
    assert (v1.seed, v1.count, v1.issue_from, v1.per_customer) == (
        20261205,
        50,
        date(2026, 11, 2),
        5,
    )


def test_manifest_check_detects_changed_files(tmp_path: Path) -> None:
    set_dir = tmp_path / "s"
    manifest = make_set.build(SMALL, set_dir=set_dir, font=None)
    assert manifest["settings"] == {
        "seed": 7,
        "count": 3,
        "issue_from": "2026-11-02",
        "per_customer": 1,
    }
    assert set(manifest["files"]) == {
        f"order-000{i}.{ext}" for i in (1, 2, 3) for ext in ("pdf", "json")
    }
    assert manifest["generator"]["version"]
    assert make_set.check(SMALL, set_dir=set_dir, font=None) == []
    assert make_set.verify_files(set_dir) == []

    # 置いてあるファイルが変わった（実行器はこれで断る）
    pdf = set_dir / "files" / "order-0002.pdf"
    pdf.write_bytes(pdf.read_bytes() + b"\n")
    assert make_set.verify_files(set_dir) == ["order-0002.pdf"]

    # 作り直した結果が目録と合わない（生成器や設定が変わった）
    other = make_set.SetConfig(seed=8, count=3, issue_from=date(2026, 11, 2), per_customer=1)
    assert make_set.check(other, set_dir=set_dir, font=None)
    with pytest.raises(make_set.SetMismatch):
        make_set.build(other, set_dir=set_dir, font=None)
    # 合わなければ、目録もファイルも書き換えない
    assert json.loads((set_dir / "manifest.json").read_text(encoding="utf-8")) == manifest
    assert make_set.verify_files(set_dir) == ["order-0002.pdf"]


def test_runner_refuses_a_set_whose_files_changed(tmp_path: Path, db_urls: dict[str, str]) -> None:
    sets = tmp_path / "sets"
    make_set.build(SMALL, set_dir=sets / "small", font=None)
    truth = sets / "small" / "files" / "order-0001.json"
    truth.write_text(truth.read_text(encoding="utf-8") + " ", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        _run(sets, tmp_path / "runs", db_urls)
    assert exc.value.code != 0
    assert not (tmp_path / "runs").exists()


# ---- 本物の外部の部品を作らない ----


def test_runner_never_calls_cloud_adapters(
    sets_dir: Path, tmp_path: Path, db_urls: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import juhacchu.adapters as adapters
    from juhacchu.adapters.cloud_tasks import CloudTasksQueue
    from juhacchu.adapters.firestore import FirestoreSummaryStore
    from juhacchu.adapters.gcs import GcsBlobStore
    from juhacchu.adapters.local import HttpTaskQueue
    from juhacchu.llm.vertex import VertexLlm

    def forbidden(*args: object, **kwargs: object) -> None:
        raise AssertionError("cloud adapter constructed")

    for cls in (CloudTasksQueue, FirestoreSummaryStore, GcsBlobStore, HttpTaskQueue, VertexLlm):
        monkeypatch.setattr(cls, "__init__", forbidden)
    for name in ("build_summary_store", "build_task_queue", "build_blob_store"):
        monkeypatch.setattr(adapters, name, forbidden)

    run_dir = _run(sets_dir, tmp_path / "runs", db_urls)
    results = _results(run_dir)
    assert len(results) == 3
    assert all(r["final"]["status"] in STOPPED for r in results)


def test_estimate_lists_tokens_and_cost_when_prices_exist(tmp_path: Path) -> None:
    models = {
        "intake": "m-lite",
        "extraction": "m-flash",
        "reply": "m-lite",
        "embedding": "m-embed",
    }
    without = run_eval.estimate(50, models, prices_path=tmp_path / "missing.json")
    assert without["orders"] == 50
    assert without["total_cost"] is None
    assert all(row["cost"] is None for row in without["stages"])
    prices = {
        "models": {
            "m-lite": {"input_per_1m": 1.0, "output_per_1m": 2.0},
            "m-flash": {"input_per_1m": 3.0, "output_per_1m": 4.0},
            "m-embed": {"input_per_1m": 0.5, "output_per_1m": 0.0},
        },
        "currency": "USD",
    }
    (tmp_path / "prices.json").write_text(json.dumps(prices), encoding="utf-8")
    with_prices = run_eval.estimate(50, models, prices_path=tmp_path / "prices.json")
    assert with_prices["total_cost"] is not None and with_prices["total_cost"] > 0
    extraction = next(r for r in with_prices["stages"] if r["stage"] == "extraction")
    avg = run_eval.AVG_TOKENS["extraction"]
    assert extraction["input_tokens"] == 50 * avg[0]
    assert extraction["cost"] == pytest.approx((50 * avg[0] * 3.0 + 50 * avg[1] * 4.0) / 1e6)
