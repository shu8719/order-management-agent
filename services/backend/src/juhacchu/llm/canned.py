"""手元用の決まった応答を返す Llm（`JUHACCHU_LLM=canned`）。本物の Gemini を呼ばずに通しで動かす。

受付は「注文書、取引先 = 手元の種の1社目」。
読取は、見本の注文書（data/samples/order-sample-01.pdf）と同じ3行の注文
（品番・品名・単位・単価は見本の品番マスタの値、確信度 0.95）。
照合は品番の完全一致で通り、在庫係は見本の在庫（P-1001・P-2001）と
製作日数（P-3001）で回答納期を決める。
埋め込みは、文の文字 n-gram（1〜3文字）を 768 次元に振り分けた正規化済みのベクトル
（同じ文なら同じ、似た文ほど近い。手元で照合を通しで動かすための代わりで、意味は見ない）。
"""

import hashlib
import math
import unicodedata
from collections.abc import Sequence

from pydantic import BaseModel

from juhacchu.llm.port import EMBED_DIM, EmbedResult, EmbedTask, LlmResult
from juhacchu.pipeline.extraction import ExtractedLine, ExtractionOutput, ReadValue
from juhacchu.pipeline.intake import IntakeOutput
from juhacchu.pipeline.reply import ReplyOutput
from juhacchu.tenants.dev_seed import FIRST_CUSTOMER_CODE


def _v[T](value: T) -> ReadValue[T]:
    return ReadValue(value=value, confidence=0.95)


_RESPONSES: dict[type[BaseModel], BaseModel] = {
    IntakeOutput: IntakeOutput(
        doc_type="order", customer_code=FIRST_CUSTOMER_CODE, multiple_orders=False
    ),
    ExtractionOutput: ExtractionOutput(
        order_number=_v("KK-2026-1203-01"),
        requested_date=_v("2026-12-18"),
        lines=[
            ExtractedLine(
                line_no=n,
                raw_name=_v(name),
                raw_code=_v(code),
                quantity=_v(qty),
                unit=_v(unit),
                unit_price=_v(price),
            )
            for n, name, code, qty, unit, price in (
                (1, "六角ボルト M8x30", "P-1001", 200, "本", 12),
                (2, "ベアリング 6204ZZ", "P-2001", 50, "個", 480),
                (3, "アルミ固定ブラケット A型", "P-3001", 20, "個", 1250),
            )
        ],
    ),
    ReplyOutput: ReplyOutput(
        subject="ご注文の受注確認とご回答",
        body=(
            "ご担当者様\n\nいつもお世話になっております。\n"
            "このたびはご注文をいただき、ありがとうございます。ご注文を確かに承りました。\n"
            "納期につきましては、確認でき次第、あらためてご連絡します。\n\n"
            "今後ともよろしくお願い申し上げます。"
        ),
    ),
}


def _bucket(gram: str) -> tuple[int, float]:
    """n-gram の振り分け先と符号（hash() は起動ごとに変わるので blake2b で決める）。"""
    digest = hashlib.blake2b(gram.encode(), digest_size=8).digest()
    n = int.from_bytes(digest, "big")
    return n % EMBED_DIM, 1.0 if (n >> 32) & 1 else -1.0


def canned_vector(text: str) -> list[float]:
    s = unicodedata.normalize("NFKC", text).upper()
    v = [0.0] * EMBED_DIM
    for size in (1, 2, 3):
        for i in range(len(s) - size + 1):
            index, sign = _bucket(s[i : i + size])
            v[index] += sign
    norm = math.sqrt(math.fsum(x * x for x in v))
    if norm == 0:  # 空の文: 0 ベクトルは cosine が決まらないので、決まった単位ベクトルにする
        v[0] = 1.0
        return v
    return [x / norm for x in v]


class CannedLlm:
    def generate[T: BaseModel](
        self,
        *,
        model: str,
        prompt: str,
        images: Sequence[bytes],
        schema: type[T],
        timeout_seconds: float | None = None,
    ) -> LlmResult[T]:
        canned = _RESPONSES.get(schema)
        if canned is None:
            raise LookupError(f"no canned response for {schema.__name__}")
        value = schema.model_validate(canned.model_dump())
        if isinstance(value, ExtractionOutput) and images:
            # 注文書ごとに注文番号を変える（同じ書類は同じ番号で、重複の確かめ（guards）が働く）。
            # 数字だけにして、番号の形はいつも同じ
            digest = int(hashlib.sha256(images[0]).hexdigest(), 16)
            value.order_number.value = f"KK-2026-1203-{digest % 10000:04d}"
        return LlmResult(value, "canned", 0, 0)

    def embed(
        self,
        *,
        model: str,
        texts: Sequence[str],
        task: EmbedTask,
        timeout_seconds: float | None = None,
    ) -> EmbedResult:
        return EmbedResult([canned_vector(t) for t in texts], "canned", 0)
