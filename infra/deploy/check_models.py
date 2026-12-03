"""Settings のモデル ID と場所で、Vertex AI の Gemini を1回ずつ呼べるかを確かめる（手元の ADC）。

    source infra/deploy/config.sh   # CLOUDSDK_CORE_PROJECT・GOOGLE_CLOUD_QUOTA_PROJECT を固定
    uv run --project services/backend python infra/deploy/check_models.py \\
        [--project P] [--location L] [--intake-model M] [--extraction-model M] \\
        [--reply-model M] [--embedding-model M] [--embedding-location L] \\
        [--embedding-batch-size N]

引数を省くと `Settings` の既定（`intake_model`・`extraction_model`・`reply_model`・`llm_location`・
`embedding_model`・`embedding_location`（空なら `llm_location`）・`embedding_batch_size`）を使う。
project の既定は `GOOGLE_CLOUD_PROJECT` か `CLOUDSDK_CORE_PROJECT`。
見本の注文書（data/samples/order-sample-01.pdf）の1ページ目を画像にして渡し、書類の種類だけを
答えさせる。回答係のモデルは、回答係と同じ呼び方（画像なし・件名と本文の JSON）で1回呼ぶ。
モデルごとに「答えたモデル・トークン数・答え」か、失敗の理由を出す。
埋め込みは、照合係と同じ呼び方（2文を `embedding_batch_size` 件ずつ・task 付き）で呼び、文ごとに
768 次元か、トークン数が返るかを確かめる。トークン数が返らないときは WARN の行で知らせる
（stage_runs の input_tokens が 0 になる。失敗にはしない）。1つでも失敗すれば終了コード 1。
"""

import argparse
import os
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from juhacchu.documents.validate import render_pages
from juhacchu.llm.port import EMBED_DIM
from juhacchu.llm.vertex import VertexLlm
from juhacchu.settings import Settings

SAMPLE = Path(__file__).resolve().parents[2] / "data" / "samples" / "order-sample-01.pdf"


class Probe(BaseModel):
    doc_type: Literal["order", "other"]
    customer_name: str | None


class ReplyProbe(BaseModel):  # 回答係の ReplyOutput と同じ形
    subject: str
    body: str


def main() -> int:
    defaults = Settings(environment="prod")
    p = argparse.ArgumentParser()
    p.add_argument(
        "--project",
        default=os.environ.get("GOOGLE_CLOUD_PROJECT") or os.environ.get("CLOUDSDK_CORE_PROJECT"),
    )
    p.add_argument("--location", default=defaults.llm_location)
    p.add_argument("--intake-model", default=defaults.intake_model)
    p.add_argument("--extraction-model", default=defaults.extraction_model)
    p.add_argument("--reply-model", default=defaults.reply_model)
    p.add_argument("--embedding-model", default=defaults.embedding_model)
    p.add_argument(
        "--embedding-location", default=defaults.embedding_location or defaults.llm_location
    )
    p.add_argument("--embedding-batch-size", type=int, default=defaults.embedding_batch_size)
    a = p.parse_args()
    if not a.project:
        print("set --project or GOOGLE_CLOUD_PROJECT", file=sys.stderr)
        return 2

    llm = VertexLlm(a.project, a.location, embed_location=a.embedding_location)
    image = render_pages(SAMPLE.read_bytes(), "pdf")[0]  # アップロードと同じ描き方
    prompt = (
        "添付の画像は書類の1ページ目です。注文書なら doc_type を order、そうでなければ other に"
        "してください。customer_name には、注文を出した側の会社名を書いてください。"
    )
    failed = False
    print(
        f"project={a.project} location={a.location} embedding_location={a.embedding_location} "
        f"embedding_batch_size={a.embedding_batch_size}"
    )
    for role, model in (("intake", a.intake_model), ("extraction", a.extraction_model)):
        try:
            r = llm.generate(
                model=model, prompt=prompt, images=[image], schema=Probe, timeout_seconds=120
            )
        except Exception as e:  # 404（モデルが無い）・403（権限）などをそのまま見せる
            failed = True
            print(f"FAIL {role} {model}: {type(e).__name__}: {str(e)[:300]}")
            continue
        print(
            f"OK   {role} {model} -> model={r.model} in={r.input_tokens} out={r.output_tokens} "
            f"value={r.value.model_dump_json()}"
        )
    if not check_reply(llm, a.reply_model):
        failed = True
    if not check_embedding(llm, a.embedding_model, a.embedding_batch_size):
        failed = True
    return 1 if failed else 0


def check_reply(llm: VertexLlm, model: str) -> bool:
    """回答係と同じ呼び方（画像なし・件名と本文）で1回呼ぶ。答えは件名だけを出す。"""
    prompt = (
        "架空の取引先「架空機械株式会社」から、六角ボルト M8x30 を 100 本、回答納期 2026-12-18 で"
        "受けました。受注確認の文面の件名（subject）と本文（body）を日本語で短く書いてください。"
    )
    try:
        r = llm.generate(
            model=model, prompt=prompt, images=[], schema=ReplyProbe, timeout_seconds=120
        )
    except Exception as e:
        print(f"FAIL reply {model}: {type(e).__name__}: {str(e)[:300]}")
        return False
    print(
        f"OK   reply {model} -> model={r.model} in={r.input_tokens} out={r.output_tokens} "
        f"subject={r.value.subject!r} body_chars={len(r.value.body)}"
    )
    return True


def check_embedding(llm: VertexLlm, model: str, batch_size: int) -> bool:
    """照合係と同じ呼び方（2文を batch_size 件ずつ・task 付き）で埋め込みを呼ぶ。

    768 次元でなければ失敗。"""
    texts = ["P-1001 六角ボルト M8x30", "P-1002 ステンレスワッシャー M8"]
    vectors: list[list[float]] = []
    tokens = 0
    calls = 0
    try:
        for start in range(0, len(texts), max(batch_size, 1)):
            chunk = texts[start : start + max(batch_size, 1)]
            r = llm.embed(model=model, texts=chunk, task="document", timeout_seconds=120)
            vectors += r.vectors
            tokens += r.input_tokens
            calls += 1
    except Exception as e:  # 404・403・次元の違い（LlmOutputError）などをそのまま見せる
        print(f"FAIL embedding {model}: {type(e).__name__}: {str(e)[:300]}")
        return False
    dims = [len(v) for v in vectors]
    if len(dims) != len(texts) or any(d != EMBED_DIM for d in dims):
        print(f"FAIL embedding {model}: dimensions={dims}, expected {EMBED_DIM} x {len(texts)}")
        return False
    print(
        f"OK   embedding {model} -> texts={len(dims)} calls={calls} dimensions={dims[0]} "
        f"in={tokens}"
    )
    if tokens == 0:
        print(
            f"WARN embedding {model}: 応答にトークン数がありません（statistics.token_count・"
            "usage_metadata のどちらも無い）。stage_runs の input_tokens は 0 になります"
        )
    return True


if __name__ == "__main__":
    raise SystemExit(main())
