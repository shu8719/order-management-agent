"""照合係（設計書7.1）: 明細の品番・品名を品番マスタと照らし、品番を決める。

1. 読み取った品番を正規化して、品番マスタの品番（同じく正規化）と1件だけ一致すれば決める。
2. 次に品名を正規化して、品名と1件だけ一致すれば決める。同じ品名の品番が2件以上あれば、明細に
   単位と単価の両方があり、単位（`normalize_name` で比べる）と単価の両方が同じ品番が1件だけの
   ときに決める（段4の評価の原因3）。単価の無い明細は単位だけでは決めない（段4の最終レビュー。
   単位だけで黙って決めると、人が別の品番に気づけない）。合う品番が0件か2件以上なら次へ。
   決めたときも、同じ品名のほかの品番を候補に残す（類似度は品名の一致の 1.0）。
3. どちらでも決まらなければ「品番 品名」を埋め込み（`query`）、その会社の品番の埋め込みと
   cosine 類似度を比べる（索引は使わず、会社で絞って全件と比べる。設計書8.1）。上位3件を候補に
   し、1位が `review_criteria.match_similarity_min` 以上で、2位との差が
   `review_criteria.match_margin_min` 以上なら決める。判断は丸める前の類似度で行い、候補に残す
   類似度だけ小数4桁に丸める。候補の品番・品名・単価は検索の問い合わせで取る（読んだ後に足された
   品番も候補から落とさない）。明細の品名と同じ品名の品番が2件以上あれば、上位3件に入らなかった
   ものも候補に足す（判断には使わない。人が見比べられるように）。候補の並びは、1位、同じ品名の品番
（類似度の高い順）、残りの順で、同じ品名の品番が画面のカード（先頭の3件）に必ず出るようにする（`_ordered`）。

品番の埋め込みが無い（または `embedded_text` が今の「code name」と違う）品番は、ベクトル検索の
前に `Settings.embedding_batch_size` 件ずつ埋め込み、1回ごとに短いトランザクションで保存する
（埋め込みの呼び出しはトランザクションの外。保存は冪等で、段階が失敗しても作った分は残る）。
1回の保存が0件（呼び出しの間に品名が変わった等）なら、一部だけ埋め込まれた品番で探さずに、
段階を再試行にする（`EmbeddingsChanged`）。

明細の品番を変えたら、その明細の有効な仮引当を戻し、在庫係の結果を消す（古い品番の仮引当を
残さない。品番が同じ明細は、在庫係が引き当て直す）。

`stage_runs.output` には明細ごとに、決め方（code・name・vector・locked・undecided）、決めた
品番、候補（上位3件と、足した同じ品名の品番）と類似度を残す（段4の評価は先頭の3件で上位3件の
当たりを数える）。

人が承認で品番を選んだ・変えた明細（`product_locked`）は、品番も候補も変えない。数量と単価の
確かめ（7.3 の「異常」）は、品番が決まったすべての明細（人が選んだ明細も）について行う。
取引先を直すと照合からやり直すのは、過去平均が取引先ごとに変わるため（7.2 規則5）。
"""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal
from uuid import UUID

from sqlalchemy import Engine, func, or_, select
from sqlalchemy.orm import Session

from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Order, OrderLine, Product
from juhacchu.llm.port import EmbedResult, EmbedTask, Llm
from juhacchu.pipeline.allocation import release_allocations
from juhacchu.pipeline.handlers import StageContext, StageHandler, StageResult, StageUsage
from juhacchu.pipeline.normalize import normalize_code, normalize_name
from juhacchu.pipeline.stages import Stage, llm_timeout_seconds
from juhacchu.tenants.settings import load_settings

if TYPE_CHECKING:
    from juhacchu.worker.app import WorkerDeps

TOP_K = 3
# 候補に残す類似度の桁（判断は丸める前の値で行う）
SCORE_DIGITS = 4
# 類似度の比べ方の誤差。埋め込みは float4（有効数字およそ7桁）で保存されるので、0.85 − 0.80 が
# 0.04999997 になるような 1e-6 未満の差は同じとみなす（丸めた後の 0.0001 の差は区別する）
_EPS = 1e-6

EMPTY_MASTER = "品番マスタに品目がありません。品番マスタを登録してください。"


class EmbeddingsChanged(RuntimeError):
    """品番の埋め込みの1回の保存が0件だった（呼び出しの間に品番の文が変わった）。段階を再試行する。"""


Method = Literal["code", "name", "vector", "locked", "undecided"]


def undecided(line_no: int) -> str:
    return f"{line_no}行目の品番を決めきれませんでした。候補から選んでください。"


def quantity_far(line_no: int, average: float) -> str:
    return (
        f"{line_no}行目の数量が、この取引先のいつもの量（平均 {_number(average)}）より"
        "大きく外れています。確かめてください。"
    )


def price_differs(line_no: int, master_price: int) -> str:
    return f"{line_no}行目の単価が品番マスタ（{master_price:,}円）と違います。確かめてください。"


def _number(value: float) -> str:
    """平均の表示: 小数1桁まで、整数なら小数点なし、3桁ごとにカンマ。"""
    rounded = round(value, 1)
    if rounded == int(rounded):
        return f"{int(rounded):,}"
    return f"{rounded:,.1f}"


def document_text(code: str, name: str) -> str:
    """品番マスタの側の埋め込みの文（`products.embedded_text` にも残す）。"""
    return f"{code} {name}"


def query_text(raw_code: str | None, raw_name: str) -> str:
    """明細の側の埋め込みの文: 正規化した「品番 品名」（空の部分は除く）。"""
    parts = (normalize_code(raw_code or ""), normalize_name(raw_name))
    return " ".join(p for p in parts if p)


@dataclass(frozen=True)
class _Line:
    id: UUID
    line_no: int
    raw_code: str | None
    raw_name: str
    quantity: int | None
    unit: str | None
    unit_price: int | None
    locked: bool
    product_id: UUID | None


@dataclass(frozen=True)
class _Product:
    id: UUID
    code: str
    name: str
    unit_price: int | None
    unit: str | None = None  # 検索の問い合わせの候補には要らない（単位で選ぶのは品名の一致だけ）


@dataclass(frozen=True)
class _Match:
    method: Method
    product_id: UUID | None
    candidates: list[dict[str, object]]


def _candidate(product: _Product, score: float) -> dict[str, object]:
    return {
        "product_id": str(product.id),
        "code": product.code,
        "name": product.name,
        "score": round(score, SCORE_DIGITS),
    }


def _unique[K](index: dict[K, list[_Product]], key: K) -> _Product | None:
    found = index.get(key, [])
    return found[0] if len(found) == 1 else None


def _same_name(line: _Line, by_name: dict[str, list[_Product]]) -> list[_Product]:
    """明細の品名と同じ品名の品番が2件以上あれば、その品番（品番の順）。1件以下なら空。"""
    found = by_name.get(normalize_name(line.raw_name), [])
    return sorted(found, key=lambda p: p.code) if len(found) >= 2 else []


def _by_unit(line: _Line, same_name: Sequence[_Product]) -> _Product | None:
    """同じ品名の品番のうち、明細の単位と単価の両方が同じ品番が1件だけならそれ。

    明細に単位か単価が無ければ決めない（単位だけで決めない）。
    """
    if line.unit is None or line.unit_price is None or not (unit := normalize_name(line.unit)):
        return None
    fits = [
        p
        for p in same_name
        if p.unit is not None and normalize_name(p.unit) == unit and p.unit_price == line.unit_price
    ]
    return fits[0] if len(fits) == 1 else None


def _exact(
    line: _Line, by_code: dict[str, list[_Product]], by_name: dict[str, list[_Product]]
) -> _Match | None:
    """正規化した品番、次に品名で、1件だけ一致する品番。品名が2件以上と一致したら単位と単価で
    選び、同じ品名のほかの品番も候補に残す。"""
    code = normalize_code(line.raw_code or "")
    if code and (found := _unique(by_code, code)) is not None:
        return _Match("code", found.id, [_candidate(found, 1.0)])
    name = normalize_name(line.raw_name)
    if name and (found := _unique(by_name, name)) is not None:
        return _Match("name", found.id, [_candidate(found, 1.0)])
    siblings = _same_name(line, by_name)
    if (found := _by_unit(line, siblings)) is not None:
        others = [p for p in siblings if p.id != found.id]
        return _Match("name", found.id, [_candidate(p, 1.0) for p in [found, *others]])
    return None


def decides(scores: Sequence[float], similarity_min: float, margin_min: float) -> bool:
    """類似度の高い順の `scores` で、1位に決めるか: 1位が `similarity_min` 以上で、2位との差が
    `margin_min` 以上（2位が無ければ差は見ない）。評価の基準の見直し（data/eval/tune.py）も使う。"""
    if not scores or scores[0] < similarity_min - _EPS:
        return False
    return len(scores) < 2 or scores[0] - scores[1] >= margin_min - _EPS


def _decide(
    scored: Sequence[tuple[_Product, float]], similarity_min: float, margin_min: float
) -> _Product | None:
    if decides([s for _, s in scored], similarity_min, margin_min):
        return scored[0][0]
    return None


def embed_tokens(results: Sequence[EmbedResult]) -> int | None:
    """埋め込みの呼び出しのトークン数の合計。数の無い呼び出しが1つでもあれば None（不明）。"""
    counts = [r.input_tokens for r in results]
    if any(c is None for c in counts):
        return None
    return sum(c for c in counts if c is not None)


def _embed(llm: Llm, model: str, texts: Sequence[str], task: EmbedTask) -> EmbedResult:
    return llm.embed(
        model=model, texts=texts, task=task, timeout_seconds=llm_timeout_seconds(Stage.matching)
    )


def ensure_product_embeddings(
    engine: Engine, tenant_id: UUID, llm: Llm, model: str, batch_size: int
) -> list[EmbedResult]:
    """埋め込みの無い・古い品番を、`batch_size` 件ずつ、無くなるまで埋め込んで保存する。

    読む・保存するのはそれぞれ短いトランザクション、埋め込みの呼び出しはその外。保存は、
    品番の文がまだ同じときだけ（呼び出しの間に名前が変わった品番は、次の回でまた拾う）。
    1件も保存できなかった回は `EmbeddingsChanged` で止める（名前が変わり続けても終わり、
    一部だけ埋め込まれた品番で探さない。段階の失敗として再試行される）。
    埋め込みの呼び出しが失敗したら例外のまま（段階の失敗として再試行される）。
    """
    stale = or_(
        Product.embedding.is_(None),
        Product.embedded_text.is_distinct_from(Product.code + " " + Product.name),
    )
    results: list[EmbedResult] = []
    while True:
        with tenant_session(engine, tenant_id) as session:
            rows = session.execute(
                select(Product.id, Product.code, Product.name)
                .where(Product.tenant_id == tenant_id, stale)
                .order_by(Product.code)
                .limit(batch_size)
            ).all()
        if not rows:
            return results
        texts = [document_text(code, name) for _, code, name in rows]
        result = _embed(llm, model, texts, "document")
        results.append(result)
        saved = 0
        with tenant_session(engine, tenant_id) as session:
            for (product_id, _, _), doc, vector in zip(rows, texts, result.vectors, strict=True):
                product = session.get(Product, product_id)
                if product is None or document_text(product.code, product.name) != doc:
                    continue
                product.embedding = vector
                product.embedded_text = doc
                saved += 1
        if saved == 0:
            raise EmbeddingsChanged(
                f"none of {len(rows)} product embeddings could be saved (products changed)"
            )


def _nearest(
    session: Session, tenant_id: UUID, vector: list[float]
) -> list[tuple[_Product, float]]:
    """その会社の品番から、cosine 類似度の高い順に `TOP_K` 件（類似度は丸めない）。

    品番・品名・単価もこの問い合わせで取る（段階の初めに読んだ一覧に無い品番も候補にする）。
    """
    distance = Product.embedding.cosine_distance(vector)
    rows = session.execute(
        select(Product.id, Product.code, Product.name, Product.unit_price, distance)
        .where(Product.tenant_id == tenant_id, Product.embedding.is_not(None))
        .order_by(distance, Product.code)
        .limit(TOP_K)
    ).all()
    return [
        (_Product(product_id, code, name, unit_price), 1.0 - float(d))
        for product_id, code, name, unit_price, d in rows
    ]


def _also(
    session: Session,
    tenant_id: UUID,
    vector: list[float],
    scored: Sequence[tuple[_Product, float]],
    same_name: Sequence[_Product],
) -> list[tuple[_Product, float]]:
    """上位 `TOP_K` 件に入らなかった同じ品名の品番と類似度（高い順。候補の後ろに足す分）。

    埋め込みの無い品番（読んだ後に品名が変わった等）は足さない。
    """
    shown = {p.id for p, _ in scored}
    missing = {p.id: p for p in same_name if p.id not in shown}
    if not missing:
        return []
    distance = Product.embedding.cosine_distance(vector)
    rows = session.execute(
        select(Product.id, distance)
        .where(
            Product.tenant_id == tenant_id,
            Product.id.in_(missing),
            Product.embedding.is_not(None),
        )
        .order_by(distance, Product.code)
    ).all()
    return [(missing[product_id], 1.0 - float(d)) for product_id, d in rows]


def _ordered(
    scored: Sequence[tuple[_Product, float]],
    also: Sequence[tuple[_Product, float]],
    same_name: Sequence[_Product],
) -> list[tuple[_Product, float]]:
    """候補の並び: 1位、同じ品名の品番（類似度の高い順）、残り（類似度の高い順）。

    画面のカードは先頭の3件しか出さないので、同じ品名の品番が類似度で4番目以降になっても、
    3件目より前に置く（人が見比べられるように。段4の評価の持ち越し）。同じ品名の品番が無ければ
    類似度の順のまま。
    """
    everyone = [*scored, *also]
    if not same_name or not everyone:
        return everyone
    siblings = {p.id for p in same_name}
    first = everyone[0]
    rest = everyone[1:]
    return [
        first,
        *sorted((x for x in rest if x[0].id in siblings), key=lambda x: -x[1]),
        *(x for x in rest if x[0].id not in siblings),
    ]


def _averages(
    session: Session, order_id: UUID, customer_id: UUID, product_ids: set[UUID]
) -> dict[UUID, float]:
    """その取引先の、確定した注文の明細の数量の平均（品番ごと。過去が無い品番は載せない）。"""
    rows = session.execute(
        select(OrderLine.product_id, func.avg(OrderLine.quantity))
        .join(Order, Order.id == OrderLine.order_id)
        .where(
            Order.status == "confirmed",
            Order.customer_id == customer_id,
            Order.id != order_id,
            OrderLine.product_id.in_(product_ids),
            OrderLine.quantity.is_not(None),
        )
        .group_by(OrderLine.product_id)
    ).all()
    return {product_id: float(avg) for product_id, avg in rows if product_id is not None}


def matching_handler(deps: "WorkerDeps", llm: Llm) -> StageHandler:
    def handle(ctx: StageContext) -> StageResult:
        engine = deps.engine
        if engine is None:
            raise RuntimeError("worker has no database engine")
        model = deps.settings.embedding_model
        batch_size = deps.settings.embedding_batch_size
        # 入力を読む短いトランザクション（埋め込みを呼ぶ間は握らない）
        with tenant_session(engine, ctx.tenant_id) as session:
            order = session.get(Order, ctx.order_id)
            if order is None:
                raise LookupError(f"order {ctx.order_id} not found")
            customer_id = order.customer_id
            criteria = load_settings(session, ctx.tenant_id).review_criteria
            lines = [
                _Line(
                    ln.id,
                    ln.line_no,
                    ln.raw_code,
                    ln.raw_name,
                    ln.quantity,
                    ln.unit,
                    ln.unit_price,
                    ln.product_locked,
                    ln.product_id,
                )
                for ln in session.scalars(
                    select(OrderLine)
                    .where(OrderLine.order_id == ctx.order_id)
                    .order_by(OrderLine.line_no)
                )
            ]
            products = {
                row.id: _Product(row.id, row.code, row.name, row.unit_price, row.unit)
                for row in session.execute(
                    select(
                        Product.id, Product.code, Product.name, Product.unit_price, Product.unit
                    ).where(Product.tenant_id == ctx.tenant_id)
                )
            }

        by_code: dict[str, list[_Product]] = defaultdict(list)
        by_name: dict[str, list[_Product]] = defaultdict(list)
        for p in products.values():
            by_code[normalize_code(p.code)].append(p)
            by_name[normalize_name(p.name)].append(p)

        matches: dict[UUID, _Match] = {}
        pending: list[tuple[_Line, str]] = []
        for line in lines:
            if line.locked:
                matches[line.id] = _Match("locked", line.product_id, [])
            elif (found := _exact(line, by_code, by_name)) is not None:
                matches[line.id] = found
            elif products and (q := query_text(line.raw_code, line.raw_name)):
                pending.append((line, q))  # 同じ品名の品番は、検索の後に候補へ足す
            else:
                matches[line.id] = _Match("undecided", None, [])

        # ベクトル検索（埋め込みの呼び出しはトランザクションの外）
        embeds: list[EmbedResult] = []
        searched: dict[UUID, _Product] = {}  # 検索で見つかった品番（読んだ後に足された品番も）
        if pending:
            embeds += ensure_product_embeddings(engine, ctx.tenant_id, llm, model, batch_size)
            vectors: list[list[float]] = []
            for start in range(0, len(pending), batch_size):
                chunk = [q for _, q in pending[start : start + batch_size]]
                result = _embed(llm, model, chunk, "query")
                embeds.append(result)
                vectors += result.vectors
            with tenant_session(engine, ctx.tenant_id) as session:
                for (line, _), vector in zip(pending, vectors, strict=True):
                    scored = _nearest(session, ctx.tenant_id, vector)
                    searched.update({p.id: p for p, _ in scored})
                    chosen = _decide(
                        scored, criteria.match_similarity_min, criteria.match_margin_min
                    )
                    siblings = _same_name(line, by_name)
                    also = _also(session, ctx.tenant_id, vector, scored, siblings)
                    matches[line.id] = _Match(
                        "vector" if chosen is not None else "undecided",
                        chosen.id if chosen is not None else None,
                        [_candidate(p, s) for p, s in _ordered(scored, also, siblings)],
                    )

        # 確かめ（7.3）
        decided = {m.product_id for m in matches.values() if m.product_id is not None}
        averages: dict[UUID, float] = {}
        if customer_id is not None and decided:
            with tenant_session(engine, ctx.tenant_id) as session:
                averages = _averages(session, ctx.order_id, customer_id, decided)
        reasons: list[str] = []
        empty_master = not products and any(not ln.locked for ln in lines)
        if empty_master:
            reasons.append(EMPTY_MASTER)
        for line in lines:
            match = matches[line.id]
            if match.product_id is None:
                if not empty_master:
                    reasons.append(undecided(line.line_no))
                continue
            average = averages.get(match.product_id)
            if (
                average is not None
                and line.quantity is not None
                and line.quantity >= criteria.quantity_ratio_max * average - _EPS
            ):
                reasons.append(quantity_far(line.line_no, average))
            product = products.get(match.product_id) or searched.get(match.product_id)
            master_price = product.unit_price if product is not None else None
            if (
                master_price is not None
                and line.unit_price is not None
                and line.unit_price != master_price
            ):
                reasons.append(price_differs(line.line_no, master_price))

        def persist(session: Session, order: Order) -> None:
            moved: list[UUID] = []  # 品番が変わった明細
            for line_id, match in matches.items():
                if match.method == "locked":
                    continue
                row = session.get(OrderLine, line_id)
                if row is None or row.product_locked:
                    continue
                if row.product_id != match.product_id:
                    moved.append(row.id)
                row.product_id = match.product_id
                row.match_candidates = list(match.candidates)
            session.flush()
            if moved:  # 注文の行は runner がロックしている
                release_allocations(session, order.id, deps.clock.now(), line_ids=moved)

        usage = StageUsage(embeds[-1].model, embed_tokens(embeds), 0) if embeds else None
        return StageResult(
            output={
                "lines": [
                    {
                        "line_no": line.line_no,
                        "method": matches[line.id].method,
                        "product_id": (
                            str(pid) if (pid := matches[line.id].product_id) is not None else None
                        ),
                        "candidates": [
                            {k: c[k] for k in ("product_id", "code", "score")}
                            for c in matches[line.id].candidates
                        ],
                    }
                    for line in lines
                ],
                "embed_calls": len(embeds),
            },
            review_reasons=reasons,
            progress_text=None,
            persist=persist,
            usage=usage,
            input={
                "model": model,
                "product_count": len(products),
                "match_similarity_min": criteria.match_similarity_min,
                "match_margin_min": criteria.match_margin_min,
                "quantity_ratio_max": criteria.quantity_ratio_max,
            },
        )

    return handle
