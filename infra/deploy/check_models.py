"""Settings のモデル ID と場所で、Vertex AI の Gemini を1回ずつ呼べるかを確かめる（手元の ADC）。

    source infra/deploy/config.sh   # CLOUDSDK_CORE_PROJECT・GOOGLE_CLOUD_QUOTA_PROJECT を固定
    uv run --project services/backend python infra/deploy/check_models.py \\
        [--project P] [--location L] [--intake-model M] [--extraction-model M] \\
        [--embedding-model M] [--embedding-location L]

引数を省くと `Settings` の既定（`intake_model`・`extraction_model`・`llm_location`・
`embedding_model`・`embedding_location`（空なら `llm_location`））を使う。
project の既定は `GOOGLE_CLOUD_PROJECT` か `CLOUDSDK_CORE_PROJECT`。
見本の注文書（data/samples/order-sample-01.pdf）の1ページ目を画像にして渡し、書類の種類だけを
答えさせる。モデルごとに「答えたモデル・トークン数・答え」か、失敗の理由を出す。
埋め込みは、照合係と同じ呼び方（2文・task 付き）で1回呼び、文ごとに 768 次元か、トークン数が
返るかを確かめる。トークン数が返らないときは WARN の行で知らせる（stage_runs の input_tokens が
0 になる。失敗にはしない）。1つでも失敗すれば終了コード 1。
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
    p.add_argument("--embedding-model", default=defaults.embedding_model)
    p.add_argument(
        "--embedding-location", default=defaults.embedding_location or defaults.llm_location
    )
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
    print(f"project={a.project} location={a.location} embedding_location={a.embedding_location}")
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
    if not check_embedding(llm, a.embedding_model):
        failed = True
    return 1 if failed else 0


def check_embedding(llm: VertexLlm, model: str) -> bool:
    """照合係と同じ呼び方（2文・task 付き）で埋め込みを呼ぶ。768 次元でなければ失敗。"""
    texts = ["P-1001 六角ボルト M8x30", "P-1002 ステンレスワッシャー M8"]
    try:
        r = llm.embed(model=model, texts=texts, task="document", timeout_seconds=120)
    except Exception as e:  # 404・403・次元の違い（LlmOutputError）などをそのまま見せる
        print(f"FAIL embedding {model}: {type(e).__name__}: {str(e)[:300]}")
        return False
    dims = [len(v) for v in r.vectors]
    if len(dims) != len(texts) or any(d != EMBED_DIM for d in dims):
        print(f"FAIL embedding {model}: dimensions={dims}, expected {EMBED_DIM} x {len(texts)}")
        return False
    print(f"OK   embedding {model} -> texts={len(dims)} dimensions={dims[0]} in={r.input_tokens}")
    if r.input_tokens == 0:
        print(
            f"WARN embedding {model}: 応答にトークン数がありません（statistics.token_count・"
            "usage_metadata のどちらも無い）。stage_runs の input_tokens は 0 になります"
        )
    return True


if __name__ == "__main__":
    raise SystemExit(main())
