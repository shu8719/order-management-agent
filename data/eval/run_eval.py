"""評価の組を、手元の PostgreSQL の上で本物のパイプライン（`juhacchu`）に流し、結果を書く。

    uv run --project services/backend python data/eval/run_eval.py --set v1 \\
        [--llm canned|vertex] [--label <名前>] [--workers 1] [--project <Vertex の project>]

結果は `data/eval/runs/<日時>-<label>/` に `results.jsonl`（注文ごと）と `run.json`（実行の設定）。

- 接続先は手元（localhost・127.0.0.1・::1）の PostgreSQL だけ。違えば何もせずに断る。既定は
  `services/backend/scripts/dev.py` の URL（`dev.py setup` で用意した DB）。URL の `host`・
  `hostaddr`・`service`、環境変数 `PGHOSTADDR`・`PGSERVICE` も断る。つないだ後、何かを作る前に
  `cloudsqlsuperuser` の役割があれば断る（Cloud SQL Auth Proxy を 127.0.0.1 で開いた本番の DB）。
- 注文は既定で1つずつ流す（`--workers 1`）。在庫を50件で共有するので、並べると在庫係の判定と
  止まった理由が回ごとに変わる（報告に使う回は1のまま）。
- 回ごとに新しい会社（`評価 <組> <日時>`）を作り、見本のマスタ・在庫・入荷予定を入れる。
- PDF は `ingest_document` で取り込む（受け取った時刻は正解 JSON の `issue_date` の日本時間 9:00）。
- 段階は `run_stage` を同じプロセスで呼んで進める。Cloud Tasks の代わりに手元の列、Storage の
  代わりに一時フォルダ、Firestore の代わりに記録だけ。人の承認はしない（止まった所で止める）。
- `--llm vertex` は、最初に見積もり（トークン数と、`data/eval/prices.json` があれば費用）を出し、
  確かめてから流す（`--yes` で確かめを省く）。
"""

import argparse
import json
import logging
import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter, deque
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, date, datetime
from datetime import time as dtime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Engine, make_url, select, text

EVAL = Path(__file__).resolve().parent
REPO = EVAL.parents[1]
BACKEND = REPO / "services" / "backend"
SAMPLES = REPO / "data" / "samples"
# 回に読み込む在庫・入荷予定の見本（run.json にハッシュを残す。段4の M4）
HASHED_SAMPLES = ("inventory.csv", "inbound.csv")


def sample_hashes() -> dict[str, str]:
    return {name: make_set.sha256_file(SAMPLES / name) for name in HASHED_SAMPLES}


sys.path.insert(0, str(EVAL))
sys.path.insert(0, str(BACKEND / "scripts"))
import dev  # noqa: E402  (手元の DB の URL は dev.py と同じものを使う)
import make_set  # noqa: E402
import score  # noqa: E402  (単価表の読み方は採点と同じ)

from juhacchu.adapters.local import LocalBlobStore  # noqa: E402
from juhacchu.contract.api_schemas import TenantSettings  # noqa: E402
from juhacchu.contract.firestore_docs import (  # noqa: E402
    ActivityDoc,
    MemberDoc,
    OrderSummaryDoc,
    StatsDoc,
)
from juhacchu.db.engine import make_engine, tenant_session  # noqa: E402
from juhacchu.db.models import (  # noqa: E402
    Customer,
    Document,
    Order,
    OrderLine,
    Product,
    StageRun,
)
from juhacchu.documents.ingest import ingest_document  # noqa: E402
from juhacchu.llm.port import Llm  # noqa: E402
from juhacchu.main import SystemClock, build_llm  # noqa: E402
from juhacchu.pipeline import extraction, intake, reply  # noqa: E402
from juhacchu.pipeline.build import build_handlers  # noqa: E402
from juhacchu.pipeline.handlers import StageHandler  # noqa: E402
from juhacchu.pipeline.matching import embed_tokens, ensure_product_embeddings  # noqa: E402
from juhacchu.pipeline.outbox import dispatch_outbox  # noqa: E402
from juhacchu.pipeline.runner import run_stage  # noqa: E402
from juhacchu.pipeline.stages import Stage  # noqa: E402
from juhacchu.settings import Settings  # noqa: E402
from juhacchu.tenants.masters import load_masters  # noqa: E402
from juhacchu.tenants.settings import DEFAULT_CSV_COLUMNS, load_settings  # noqa: E402
from juhacchu.worker.app import WorkerDeps  # noqa: E402

TOKYO = ZoneInfo("Asia/Tokyo")
RUNS_DIR = EVAL / "runs"
PRICES = EVAL / "prices.json"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
STAGE_ORDER = [s.value for s in Stage]
STOPPED = {"needs_review", "awaiting_approval", "failed"}
# 再試行（`retry`・`busy`）の前に待つ秒数の基数（n 回目は base * 2**n、30秒まで）
RETRY_BASE_SECONDS = 2.0

# 見積もりに使う、注文1件あたりの段階ごとの平均トークン数（入力, 出力）。基準線（baseline）と
# 改良1回目（round1）の組 v1 の記録（runs/20261204-040043-baseline・20261204-093502-round1）の
# 実測: その段階に進んだ注文ごとの、記録されたトークン数（すべての試行）の合計の平均を丸めたもの。
# トークン数の記録が無い失敗した試行（読取 13）は入らないので、実際より少し少ない。
# - intake: 1,559 / 33（100件）。
# - extraction: 2,503 / 2,278（100件。出力は思考のトークンを含む）。
# - matching: 5 / 0（87件。品番・品名の一致で決まりベクトル検索に進まない注文は 0。進んだ 24件は
#   平均 19）。
# - reply: 586 / 306（7件だけ。最終承認待ちまで進んだ注文が少ないため）。
# 品番マスタの埋め込み（見本の40件。実測 572）は1回だけなので、注文の数に掛けずに足す。
AVG_TOKENS: dict[str, tuple[int, int]] = {
    "intake": (1_560, 35),
    "extraction": (2_500, 2_280),
    "matching": (5, 0),
    "reply": (590, 310),
}
MASTER_EMBED_TOKENS = 600
_STAGE_MODEL = {
    "intake": "intake",
    "extraction": "extraction",
    "matching": "embedding",
    "reply": "reply",
}


class NotLocalDatabase(RuntimeError):
    pass


# libpq が URL の host より優先する・別の接続先に差し替える、URL の引数と環境変数
_OVERRIDE_PARAMS = ("host", "hostaddr", "service")
_OVERRIDE_ENV = ("PGHOSTADDR", "PGSERVICE")
# Cloud SQL のインスタンスには必ずある役割（手元の PostgreSQL には無い）
_CLOUD_SQL_PROBE = text("SELECT 1 FROM pg_roles WHERE rolname = 'cloudsqlsuperuser'")


def require_local(url: str) -> None:
    """接続先が手元の PostgreSQL でなければ `NotLocalDatabase`（パスワードは出さない）。

    つなぐ前に分かることだけを見る。Cloud SQL Auth Proxy（infra/deploy/config.sh は
    127.0.0.1:15432 で開く）の先は、つないだ後に `connect_local` が見分ける。
    """
    parsed = make_url(url)
    overrides = sorted(k for k in parsed.query if k.lower() in _OVERRIDE_PARAMS)
    if parsed.host not in LOCAL_HOSTS or overrides:
        shown = parsed.host or "(none)"
        raise NotLocalDatabase(f"refusing non-local database host {shown!r} (query {overrides})")
    env = [name for name in _OVERRIDE_ENV if os.environ.get(name)]
    if env:
        raise NotLocalDatabase(f"refusing to connect while {', '.join(env)} is set")


def connect_local(url: str) -> Engine:
    """`require_local` を通してからつなぎ、Cloud SQL でないことを確かめた engine を返す。"""
    require_local(url)
    engine = make_engine(url)
    try:
        with engine.connect() as c:
            cloud_sql = c.execute(_CLOUD_SQL_PROBE).first() is not None
    except BaseException:
        engine.dispose()
        raise
    if cloud_sql:
        engine.dispose()
        raise NotLocalDatabase("refusing a Cloud SQL instance (role cloudsqlsuperuser exists)")
    return engine


def error_class(error: str | None) -> str | None:
    """`stage_runs.error`（「型: 本文」）から型の名前だけを取る（本文はパラメータを含みうる）。"""
    if error is None:
        return None
    return error.split(":", 1)[0].strip() if ":" in error else error


def jst_morning(issue: date) -> datetime:
    """発行日の日本時間 9:00（UTC の tz 付き）。評価の「受け取った日時」にする。"""
    return datetime.combine(issue, dtime(9), tzinfo=TOKYO).astimezone(UTC)


# ---- 手元の部品（Cloud Tasks・Firestore の代わり） ----


class LocalTaskQueue:
    """注文ごとの手元のタスクの列（TaskQueue）。同じ task_name の二度目は無視する。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._names: set[str] = set()
        self._queues: dict[UUID, deque[dict[str, object]]] = {}

    def enqueue(self, *, task_name: str, url_path: str, payload: dict[str, object]) -> None:
        with self._lock:
            if task_name in self._names:
                return
            self._names.add(task_name)
            order_id = UUID(str(payload["order_id"]))
            self._queues.setdefault(order_id, deque()).append(dict(payload))

    def pop(self, order_id: UUID) -> dict[str, object] | None:
        with self._lock:
            queue = self._queues.get(order_id)
            return queue.popleft() if queue else None

    def drop(self, order_id: UUID) -> int:
        """その注文の残りのタスクを捨てる（打ち切った注文。捨てた数を返す）。"""
        with self._lock:
            queue = self._queues.pop(order_id, deque())
            return len(queue)

    def pending(self) -> int:
        with self._lock:
            return sum(len(q) for q in self._queues.values())


@dataclass(frozen=True)
class PathStep:
    stage: str
    status: str
    at: datetime  # 記録した時刻（実時間。取り込みの要約の updatedAt は発行日なので使わない）


class PathRecordingSummaryStore:
    """表示用の書き込みを送らずに、注文ごとの状態の流れ（段階・状態・時刻）だけを記録する。"""

    def __init__(self, clock: Callable[[], datetime]) -> None:
        self._clock = clock
        self._lock = threading.Lock()
        self._paths: dict[UUID, list[PathStep]] = {}
        self._versions: dict[UUID, int] = {}

    def put_order_summary(self, tenant_id: UUID, order_id: UUID, doc: OrderSummaryDoc) -> None:
        with self._lock:
            if self._versions.get(order_id, 0) >= doc.version:
                return  # 再送・古い版
            self._versions[order_id] = doc.version
            self._paths.setdefault(order_id, []).append(
                PathStep(str(doc.stage), str(doc.status), self._clock())
            )

    def add_activity(self, tenant_id: UUID, event_id: UUID, doc: ActivityDoc) -> None:
        return None

    def put_member(self, tenant_id: UUID, uid: str, doc: MemberDoc) -> None:
        return None

    def put_stats(self, tenant_id: UUID, doc: StatsDoc) -> None:
        return None

    def path(self, order_id: UUID) -> list[PathStep]:
        with self._lock:
            return list(self._paths.get(order_id, []))


# ---- 設定・見積もり ----


# Llm は `juhacchu.main.build_llm` をそのまま使う（environment=local なら CannedLlm か、
# llm_project を求めて VertexLlm(llm_project, llm_location, embed_location=...) を作るだけで、
# エミュレータには触らない）。`main.build_worker_deps` は使わない: 手元の組み立て（`_is_local`）が
# Firestore・Auth のエミュレータを求め、Cloud Tasks の代わりに worker への HTTP を使うため。
def build_settings(llm_kind: str, project: str | None) -> Settings:
    """手元の設定。エミュレータの環境変数は要らない（Firestore・Auth を使わない）。"""
    values: dict[str, Any] = {"environment": "local", "llm": llm_kind}
    if project:
        values["llm_project"] = project
    return Settings(**values)


def models_of(settings: Settings) -> dict[str, str]:
    return {
        "intake": settings.intake_model,
        "extraction": settings.extraction_model,
        "reply": settings.reply_model,
        "embedding": settings.embedding_model,
    }


def estimate(
    orders: int, models: Mapping[str, str], *, prices_path: Path = PRICES
) -> dict[str, Any]:
    """注文の数 × 段階の平均トークン数（`AVG_TOKENS`）と、単価表があれば費用の見込み。

    単価表（`prices.json`）の形: {"currency": "USD", "models": {"<model>": {"input_per_1m": 0.1,
    "output_per_1m": 0.4}}}（100万トークンあたり）。無い・載っていない・確かめていない
    （null・`unverified`）モデルの費用は None（`score.unit_prices`）。
    """
    table: dict[str, Any] = {}
    if prices_path.is_file():
        table = json.loads(prices_path.read_text(encoding="utf-8"))
    currency = table.get("currency")
    rows: list[dict[str, Any]] = []
    for stage, (avg_in, avg_out) in AVG_TOKENS.items():
        model = models[_STAGE_MODEL[stage]]
        tokens_in = orders * avg_in + (MASTER_EMBED_TOKENS if stage == "matching" else 0)
        tokens_out = orders * avg_out
        price = score.unit_prices(table, model)
        cost = (tokens_in * price[0] + tokens_out * price[1]) / 1e6 if price else None
        rows.append(
            {
                "stage": stage,
                "model": model,
                "input_tokens": tokens_in,
                "output_tokens": tokens_out,
                "cost": cost,
            }
        )
    costs = [r["cost"] for r in rows]
    total = None if any(c is None for c in costs) else sum(costs)
    return {"orders": orders, "stages": rows, "total_cost": total, "currency": currency}


def print_estimate(est: dict[str, Any]) -> None:
    print(f"estimate for {est['orders']} orders (rough averages; see AVG_TOKENS in run_eval.py):")
    for r in est["stages"]:
        cost = "price unknown" if r["cost"] is None else f"{r['cost']:.4f} {est['currency'] or ''}"
        print(
            f"  {r['stage']:<10} {r['model']:<24} in {r['input_tokens']:>9,}"
            f"  out {r['output_tokens']:>9,}  {cost}"
        )
    if est["total_cost"] is None:
        print("  total cost: unknown (no data/eval/prices.json or model not listed)")
    else:
        print(f"  total cost: {est['total_cost']:.4f} {est['currency'] or ''}")


# ---- 会社・実行 ----


def create_eval_tenant(operator: Engine, set_name: str, now: datetime) -> tuple[UUID, str]:
    """評価用の会社を作り、見本のマスタ・在庫・入荷予定を入れる（利用者は作らない）。"""
    name = f"評価 {set_name} {now.astimezone(TOKYO):%Y-%m-%d %H:%M:%S}"
    settings = TenantSettings(csv_columns=DEFAULT_CSV_COLUMNS).model_dump(mode="json")
    with operator.begin() as c:
        tenant_id: UUID = c.execute(
            text(
                "INSERT INTO tenants (name, settings) VALUES (:n, CAST(:s AS jsonb)) RETURNING id"
            ),
            {"n": name, "s": json.dumps(settings)},
        ).scalar_one()

    def sample(file: str) -> str:
        return (SAMPLES / file).read_text(encoding="utf-8")

    load_masters(
        operator,
        tenant_id,
        customers_csv=sample("customers.csv"),
        products_csv=sample("products.csv"),
        inventory_csv=sample("inventory.csv"),
        inbound_csv=sample("inbound.csv"),
    )
    return tenant_id, name


def git_info() -> dict[str, Any]:
    def git(*args: str) -> str | None:
        try:
            done = subprocess.run(
                ["git", *args], cwd=REPO, capture_output=True, text=True, check=True
            )
        except (OSError, subprocess.CalledProcessError):
            return None
        return done.stdout.strip()

    status = git("status", "--porcelain")
    return {"commit": git("rev-parse", "HEAD"), "dirty": None if status is None else bool(status)}


@dataclass(frozen=True)
class Item:
    pdf: Path
    truth: dict[str, Any]


class Runner:
    def __init__(
        self,
        deps: WorkerDeps,
        queue: LocalTaskQueue,
        summaries: PathRecordingSummaryStore,
        tenant_id: UUID,
        *,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.deps, self.queue, self.summaries = deps, queue, summaries
        self.tenant_id = tenant_id
        self._sleep = sleep
        self._ingest_lock = threading.Lock()  # pdfium はスレッドをまたいで使わない

    @property
    def engine(self) -> Engine:
        assert self.deps.engine is not None
        return self.deps.engine

    def run_order(self, item: Item) -> dict[str, Any]:
        started = datetime.now(UTC)
        with self._ingest_lock:
            received = ingest_document(
                self.engine,
                self.deps.blobs,
                tenant_id=self.tenant_id,
                data=item.pdf.read_bytes(),
                filename=item.pdf.name,
                source="upload",
                now=jst_morning(date.fromisoformat(item.truth["issue_date"])),
            )
        if received.duplicate:
            raise RuntimeError(f"{item.pdf.name} was taken as a duplicate in a fresh tenant")
        order_id = received.order_id
        dispatch_outbox(
            self.engine,
            self.queue,
            self.summaries,
            tenant_id=self.tenant_id,
            order_id=order_id,
            now=self.deps.clock.now(),
        )
        ran_out = False
        while not ran_out and (task := self.queue.pop(order_id)) is not None:
            ran_out = not self._deliver(order_id, Stage(str(task["stage"])))
        if ran_out:
            self.queue.drop(order_id)
        stopped = datetime.now(UTC)
        result = collect(self.engine, self.tenant_id, order_id, self.summaries.path(order_id))
        return {
            "file": item.pdf.name,
            **result,
            # 止まった所（確認待ち・最終承認待ち・失敗）まで進まなかった（busy が続いて配信を
            # 使い切った等）。採点では別に数える
            "incomplete": ran_out or result["final"]["status"] not in STOPPED,
            "ingested_at": started.isoformat(),
            "stopped_at": stopped.isoformat(),
            "elapsed_ms": int((stopped - started).total_seconds() * 1000),
        }

    def _deliver(self, order_id: UUID, stage: Stage) -> bool:
        """1つのタスクを、Cloud Tasks と同じく `retry`・`busy` なら待って再配信する。

        `max_task_attempts` 回の配信を使い切った（最後も busy だった）ら False。
        """
        max_attempts = self.deps.settings.max_task_attempts
        for retry_count in range(max_attempts):
            outcome = run_stage(
                self.deps,
                tenant_id=self.tenant_id,
                order_id=order_id,
                stage=stage,
                retry_count=retry_count,
                max_attempts=max_attempts,
            )
            if outcome not in ("retry", "busy"):
                return True
            if retry_count + 1 < max_attempts:
                self._sleep(min(RETRY_BASE_SECONDS * 2**retry_count, 30.0))
        return False


def _iso(value: date | datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _without_llm(output: dict[str, Any] | None) -> dict[str, Any] | None:
    """読取の output から AI の答え（`llm`）を除く（結果には `extraction_raw` として書く）。"""
    if output is None:
        return None
    return {k: v for k, v in output.items() if k != "llm"}


def collect(
    engine: Engine, tenant_id: UUID, order_id: UUID, path: list[PathStep]
) -> dict[str, Any]:
    """注文1件の結果を DB から読む（会社を固定した `tenant_session` で）。"""
    with tenant_session(engine, tenant_id) as s:
        order = s.get(Order, order_id)
        assert order is not None
        document = s.get(Document, order.document_id)
        assert document is not None
        customer_code = (
            s.scalar(select(Customer.code).where(Customer.id == order.customer_id))
            if order.customer_id is not None
            else None
        )
        lines = s.execute(
            select(OrderLine, Product.code)
            .outerjoin(Product, Product.id == OrderLine.product_id)
            .where(OrderLine.order_id == order_id)
            .order_by(OrderLine.line_no)
        ).all()
        runs = list(
            s.execute(
                select(StageRun)
                .where(StageRun.order_id == order_id)
                .order_by(StageRun.started_at, StageRun.attempt)
            ).scalars()
        )
    runs.sort(key=lambda r: (STAGE_ORDER.index(r.stage), r.attempt))
    committed_extraction = [r for r in runs if r.stage == "extraction" and r.outcome == "committed"]
    extraction_output = committed_extraction[-1].output if committed_extraction else None
    errors = [r for r in runs if r.error is not None]
    failure = (
        {
            "stage": errors[-1].stage,
            "attempt": errors[-1].attempt,
            "error_class": error_class(errors[-1].error),
        }
        if order.status == "failed" and errors
        else None
    )
    return {
        "receipt_no": order.receipt_no,
        "order_id": str(order.id),
        "received_at": document.received_at.isoformat(),
        "status_path": [
            {"stage": p.stage, "status": p.status, "at": p.at.isoformat()} for p in path
        ],
        "final": {"stage": order.stage, "status": order.status},
        "review_reasons": list(order.review_reasons),
        "failure": failure,
        "header": {
            "customer_code": customer_code,
            "order_number": order.order_number,
            "requested_date": _iso(order.requested_date),
            "header_confidence": dict(order.header_confidence),
        },
        "lines": [
            {
                "line_no": line.line_no,
                "raw_name": line.raw_name,
                "raw_code": line.raw_code,
                "quantity": line.quantity,
                "unit": line.unit,
                "unit_price": line.unit_price,
                "confidence": dict(line.confidence),
                "product": (
                    {"id": str(line.product_id), "code": code}
                    if line.product_id is not None
                    else None
                ),
                "match_candidates": list(line.match_candidates),
                "allocation_outcome": line.allocation_outcome,
                "reply_date": _iso(line.reply_date),
            }
            for line, code in lines
        ],
        "extraction_output": _without_llm(extraction_output),
        "extraction_raw": (extraction_output or {}).get("llm"),
        "stage_runs": [
            {
                "stage": r.stage,
                "attempt": r.attempt,
                "outcome": r.outcome,
                "model": r.model,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "duration_ms": r.duration_ms,
                "input": r.input,
                "output": _without_llm(r.output),
                "error_class": error_class(r.error),
            }
            for r in runs
        ],
    }


def _load_items(set_dir: Path) -> list[Item]:
    files = set_dir / "files"
    return [
        Item(pdf, json.loads(pdf.with_suffix(".json").read_text(encoding="utf-8")))
        for pdf in sorted(files.glob("*.pdf"))
    ]


def _run_dir(runs_dir: Path, now: datetime, label: str) -> Path:
    base = f"{now.astimezone(TOKYO):%Y%m%d-%H%M%S}-{label}"
    for n in range(1, 1000):
        candidate = runs_dir / (base if n == 1 else f"{base}-{n}")
        try:
            candidate.mkdir(parents=True)
        except FileExistsError:
            continue
        return candidate
    raise RuntimeError("could not make a run directory")


def run(
    *,
    set_name: str,
    set_dir: Path,
    runs_dir: Path,
    settings: Settings,
    llm: Llm,
    label: str,
    workers: int,
    app_url: str,
    operator_url: str,
    make_handlers: Callable[[WorkerDeps, Llm], Mapping[Stage, StageHandler]] = build_handlers,
    sleep: Callable[[float], None] = time.sleep,
) -> Path:
    """組を流して結果のフォルダを返す。接続先が手元でなければ、何も作らずに `NotLocalDatabase`。

    `make_handlers`・`sleep` はテストの差し替え口（既定は本物の handler と実時間の待ち）。
    """
    started = datetime.now(UTC)
    items = _load_items(set_dir)
    require_local(app_url)  # どちらかが手元でなければ、どちらにもつながない
    require_local(operator_url)
    app_engine = connect_local(app_url)
    try:
        operator = connect_local(operator_url)
    except BaseException:
        app_engine.dispose()
        raise
    try:
        tenant_id, tenant_name = create_eval_tenant(operator, set_name, started)
        with tempfile.TemporaryDirectory(prefix="juhacchu-eval-blobs-") as blob_dir:
            clock = SystemClock()
            queue = LocalTaskQueue()
            summaries = PathRecordingSummaryStore(clock.now)
            deps = WorkerDeps(
                engine=app_engine,
                blobs=LocalBlobStore(Path(blob_dir), secrets.token_bytes(32), "/api"),
                tasks=queue,
                summaries=summaries,
                clock=clock,
                settings=settings,
                llm=llm,
            )
            deps.handlers = make_handlers(deps, llm)
            # 品番マスタの埋め込みは会社ごとに1回だけ。並んだ注文が同時に作らないよう先に作る
            embeds = ensure_product_embeddings(
                app_engine, tenant_id, llm, settings.embedding_model, settings.embedding_batch_size
            )
            run_dir = _run_dir(runs_dir, started, label)
            results_path = run_dir / "results.jsonl"
            write_lock = threading.Lock()
            runner = Runner(deps, queue, summaries, tenant_id, sleep=sleep)
            done: list[dict[str, Any]] = []

            def one(item: Item) -> None:
                result = runner.run_order(item)
                with write_lock:
                    done.append(result)
                    with results_path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(result, ensure_ascii=False) + "\n")
                    final = result["final"]
                    print(
                        f"[{len(done)}/{len(items)}] {item.pdf.name}: "
                        f"{final['stage']}/{final['status']} ({result['elapsed_ms'] / 1000:.1f}s)",
                        flush=True,
                    )

            with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
                for future in [pool.submit(one, item) for item in items]:
                    future.result()
            if queue.pending():
                raise RuntimeError(f"{queue.pending()} task(s) left in the local queue")
        with tenant_session(app_engine, tenant_id) as s:
            tenant_settings = load_settings(s, tenant_id)
    finally:
        app_engine.dispose()
        operator.dispose()
    finished = datetime.now(UTC)
    run_json = {
        "set": set_name,
        "label": label,
        "llm": settings.llm,
        "project": settings.llm_project or None,
        "models": models_of(settings),
        "locations": {
            "llm": settings.llm_location,
            "embedding": settings.embedding_location or settings.llm_location,
        },
        "prompt_versions": {
            "intake": intake.PROMPT_VERSION,
            "extraction": extraction.PROMPT_VERSION,
            "reply": reply.PROMPT_VERSION,
        },
        "review_criteria": tenant_settings.review_criteria.model_dump(mode="json"),
        "manage_inventory": tenant_settings.manage_inventory,
        "git": git_info(),
        "set_manifest_sha256": make_set.sha256_file(set_dir / "manifest.json"),
        "samples_sha256": sample_hashes(),
        "tenant": {"id": str(tenant_id), "name": tenant_name},
        "workers": workers,
        "max_task_attempts": settings.max_task_attempts,
        "libraries": make_set.library_versions(),
        "master_embedding": {
            "model": embeds[-1].model if embeds else None,
            "input_tokens": embed_tokens(embeds),  # 数の無い応答があれば null（不明）
            "calls": len(embeds),
        },
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "counts": {
            "orders": len(done),
            "incomplete": sum(1 for r in done if r["incomplete"]),
            "by_status": dict(Counter(r["final"]["status"] for r in done)),
            "by_stage": dict(Counter(r["final"]["stage"] for r in done)),
        },
    }
    (run_dir / "run.json").write_text(
        json.dumps(run_json, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return run_dir


def _confirm() -> bool:
    try:
        return input("run against Vertex AI? [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--set", required=True, help="評価の組の名前（例: v1）")
    p.add_argument("--llm", choices=("canned", "vertex"), default="canned")
    p.add_argument("--label", help="結果のフォルダ名の後ろ（既定は --llm の値）")
    p.add_argument(
        "--workers",
        type=int,
        default=1,
        help="注文を並べて流すスレッドの数（1より多いと在庫係の判定が回ごとに変わる）",
    )
    p.add_argument(
        "--project", default=os.environ.get("JUHACCHU_LLM_PROJECT"), help="Vertex AI の project"
    )
    p.add_argument("--yes", action="store_true", help="vertex の見積もりの後の確かめを省く")
    p.add_argument("--sets-dir", type=Path, default=make_set.SETS_DIR)
    p.add_argument("--runs-dir", type=Path, default=RUNS_DIR)
    p.add_argument("--app-db-url", default=dev.URLS["juhacchu_app"])
    p.add_argument("--operator-db-url", default=dev.URLS["juhacchu_operator"])
    return p


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    return _parser().parse_args(argv)


def main(argv: list[str] | None = None) -> Path:
    p = _parser()
    a = p.parse_args(argv)
    llm_kind: Literal["canned", "vertex"] = a.llm
    try:
        require_local(a.app_db_url)
        require_local(a.operator_db_url)
    except NotLocalDatabase as e:
        p.exit(2, f"run_eval: {e}\n")
    set_dir = a.sets_dir / a.set
    changed = make_set.verify_files(set_dir)
    if changed:
        p.exit(
            2,
            f"run_eval: set {a.set} does not match its manifest ({', '.join(changed[:5])}); "
            f"run make_set.py --set {a.set} first\n",
        )
    logging.basicConfig(level=logging.WARNING)
    settings = build_settings(llm_kind, a.project)
    count = len(_load_items(set_dir))
    if llm_kind == "vertex":
        if not settings.llm_project:
            p.exit(2, "run_eval: --llm vertex needs --project or JUHACCHU_LLM_PROJECT\n")
        print_estimate(estimate(count, models_of(settings)))
        if not a.yes and not _confirm():
            p.exit(1, "run_eval: cancelled\n")
    run_dir = run(
        set_name=a.set,
        set_dir=set_dir,
        runs_dir=a.runs_dir,
        settings=settings,
        llm=build_llm(settings),
        label=a.label or llm_kind,
        workers=a.workers,
        app_url=a.app_db_url,
        operator_url=a.operator_db_url,
    )
    print(f"results: {run_dir}")
    return run_dir


if __name__ == "__main__":
    main()
