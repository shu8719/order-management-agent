"""Llm の実装。VertexLlm はネットワークに出ず、偽の client と組み立てた応答で確かめる。"""

import csv
import math
import re
from typing import Any, cast

import pytest
from google import genai
from google.genai import types

from juhacchu.llm.canned import CannedLlm
from juhacchu.llm.port import EMBED_DIM, LlmOutputError
from juhacchu.llm.vertex import VertexLlm, parse_embed_response, parse_response
from juhacchu.pipeline.extraction import ExtractionOutput
from juhacchu.pipeline.intake import IntakeOutput
from juhacchu.tenants.dev_seed import FIRST_CUSTOMER_CODE, SAMPLES

GOOD = '{"doc_type": "order", "customer_code": "C001", "multiple_orders": false}'


def reply(
    text: str | None = GOOD,
    *,
    finish: types.FinishReason | None = types.FinishReason.STOP,
    block: types.BlockedReason | None = None,
    candidates: bool = True,
    thoughts: int | None = None,
) -> types.GenerateContentResponse:
    parts = [types.Part(text=text)] if text is not None else []
    return types.GenerateContentResponse(
        candidates=(
            [
                types.Candidate(
                    content=types.Content(role="model", parts=parts), finish_reason=finish
                )
            ]
            if candidates
            else []
        ),
        prompt_feedback=types.GenerateContentResponsePromptFeedback(block_reason=block)
        if block
        else None,
        usage_metadata=types.GenerateContentResponseUsageMetadata(
            prompt_token_count=1200, candidates_token_count=20, thoughts_token_count=thoughts
        ),
        model_version="gemini-3.1-flash-lite-001",
    )


def test_parse_response_reads_value_and_usage() -> None:
    result = parse_response(reply(thoughts=7), IntakeOutput, "gemini-3.1-flash-lite")
    assert result.value == IntakeOutput(
        doc_type="order", customer_code="C001", multiple_orders=False
    )
    assert result.model == "gemini-3.1-flash-lite-001"
    # 考えた分のトークンも出力として課金されるので、出力に含める
    assert (result.input_tokens, result.output_tokens) == (1200, 27)


@pytest.mark.parametrize(
    "bad",
    [
        reply("{not json"),
        reply('{"doc_type": "invoice", "customer_code": null, "multiple_orders": false}'),
        reply(""),
        reply(None),
        reply(candidates=False),
        reply(None, finish=types.FinishReason.SAFETY),
        reply(GOOD, finish=types.FinishReason.MAX_TOKENS),
        reply(None, candidates=False, block=types.BlockedReason.SAFETY),
    ],
    ids=["broken", "wrong_type", "empty", "no_parts", "no_candidates", "safety", "cut", "blocked"],
)
def test_parse_response_rejects_unusable_output(bad: types.GenerateContentResponse) -> None:
    with pytest.raises(LlmOutputError):
        parse_response(bad, IntakeOutput, "gemini-3.1-flash-lite")


class FakeModels:
    def __init__(self, response: types.GenerateContentResponse) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def generate_content(self, **kwargs: Any) -> types.GenerateContentResponse:
        self.calls.append(kwargs)
        return self.response


class FakeClient:
    def __init__(self, response: types.GenerateContentResponse) -> None:
        self.models = FakeModels(response)


def test_vertex_llm_sends_images_prompt_and_schema() -> None:
    fake = FakeClient(reply())
    llm = VertexLlm("proj", "global", client=cast(genai.Client, fake))
    result = llm.generate(
        model="gemini-3.1-flash-lite",
        prompt="判定して",
        images=[b"png-1"],
        schema=IntakeOutput,
        timeout_seconds=150,
    )
    assert result.value.customer_code == "C001"
    [call] = fake.models.calls
    assert call["model"] == "gemini-3.1-flash-lite"
    content: types.Content = call["contents"]
    assert content.role == "user"
    image, text = content.parts or []
    assert image.inline_data is not None
    assert (image.inline_data.data, image.inline_data.mime_type) == (b"png-1", "image/png")
    assert text.text == "判定して"
    config: types.GenerateContentConfig = call["config"]
    assert config.response_mime_type == "application/json"
    assert config.response_schema is IntakeOutput
    # 止まった呼び出しは、引継ぎの期限より前に失敗させる（ミリ秒で渡す）
    assert config.http_options is not None
    assert config.http_options.timeout == 150_000


def test_vertex_llm_without_timeout_leaves_client_default() -> None:
    fake = FakeClient(reply())
    llm = VertexLlm("proj", "global", client=cast(genai.Client, fake))
    llm.generate(model="m", prompt="p", images=[], schema=IntakeOutput)
    config: types.GenerateContentConfig = fake.models.calls[0]["config"]
    assert config.http_options is None


def test_vertex_llm_targets_vertex_project_and_location() -> None:
    llm = VertexLlm("proj", "global")
    assert (llm.project, llm.location) == ("proj", "global")


def test_canned_llm_answers_intake_with_first_seed_customer() -> None:
    result = CannedLlm().generate(
        model="gemini-3.1-flash-lite", prompt="", images=[b""], schema=IntakeOutput
    )
    assert result.value == IntakeOutput(
        doc_type="order", customer_code=FIRST_CUSTOMER_CODE, multiple_orders=False
    )
    assert result.model == "canned"


def test_canned_extraction_reads_the_sample_order_with_sample_master_values() -> None:
    """手元の通し（JUHACCHU_LLM=canned）が照合（品番の完全一致）と在庫を通るよう、読取の応答は
    見本の注文書（data/samples/order-sample-01.pdf）と同じ明細を、見本の品番マスタの値で返す。"""
    out = (
        CannedLlm()
        .generate(model="gemini-3.1-pro", prompt="", images=[b""], schema=ExtractionOutput)
        .value
    )
    assert re.fullmatch(r"KK-2026-1203-\d{4}", str(out.order_number.value))
    assert str(out.requested_date.value) == "2026-12-18"
    with (SAMPLES / "products.csv").open(encoding="utf-8") as f:
        master = {r["code"]: r for r in csv.DictReader(f)}
    lines = [
        (
            ln.raw_code.value,
            ln.raw_name.value,
            ln.quantity.value,
            ln.unit.value,
            ln.unit_price.value,
        )
        for ln in out.lines
    ]
    assert lines == [
        ("P-1001", "六角ボルト M8x30", 200, "本", 12),
        ("P-2001", "ベアリング 6204ZZ", 50, "個", 480),
        ("P-3001", "アルミ固定ブラケット A型", 20, "個", 1250),
    ]
    for code, name, _qty, unit, price in lines:
        assert code is not None
        row = master[code]
        assert (row["name"], row["unit"], int(row["unit_price"])) == (name, unit, price)


# ---- 埋め込み（embed） ----


def embed_reply(
    vectors: list[list[float]] | None, *, tokens: list[float | None] | None = None
) -> types.EmbedContentResponse:
    if vectors is None:
        return types.EmbedContentResponse(embeddings=None)
    counts = tokens or [None] * len(vectors)
    return types.EmbedContentResponse(
        embeddings=[
            types.ContentEmbedding(
                values=v,
                statistics=types.ContentEmbeddingStatistics(token_count=n)
                if n is not None
                else None,
            )
            for v, n in zip(vectors, counts, strict=True)
        ]
    )


def test_parse_embed_response_reads_vectors_and_tokens() -> None:
    a, b = [0.1] * EMBED_DIM, [0.2] * EMBED_DIM
    result = parse_embed_response(
        embed_reply([a, b], tokens=[3.0, 4.0]), "gemini-embedding-001", expected=2
    )
    assert result.vectors == [a, b]
    assert (result.model, result.input_tokens) == ("gemini-embedding-001", 7)


def test_parse_embed_response_without_token_counts_is_unknown() -> None:
    """トークン数が応答のどこにも無ければ 0 ではなく None（費用は「不明」）。"""
    a = [0.1] * EMBED_DIM
    result = parse_embed_response(embed_reply([a]), "gemini-embedding-001", expected=1)
    assert result.input_tokens is None
    partial = parse_embed_response(
        embed_reply([a, a], tokens=[3.0, None]), "gemini-embedding-001", expected=2
    )
    assert partial.input_tokens is None  # 一部の文だけ数があっても、合計は分からない
    total = embed_reply([a, a], tokens=[3.0, None])
    total.usage_metadata = types.UsageMetadata(prompt_token_count=9)
    assert parse_embed_response(total, "gemini-embedding-001", expected=2).input_tokens == 9


@pytest.mark.parametrize(
    ("bad", "expected"),
    [
        (embed_reply(None), 1),
        (embed_reply([]), 1),
        (embed_reply([[0.1] * EMBED_DIM]), 2),  # 数が合わない
        (embed_reply([[0.1] * 3072]), 1),  # 次元が違う
        (types.EmbedContentResponse(embeddings=[types.ContentEmbedding(values=None)]), 1),
    ],
    ids=["no_embeddings", "empty", "count_mismatch", "wrong_dimension", "no_values"],
)
def test_parse_embed_response_rejects_unusable_output(
    bad: types.EmbedContentResponse, expected: int
) -> None:
    with pytest.raises(LlmOutputError):
        parse_embed_response(bad, "gemini-embedding-001", expected=expected)


class FakeEmbedModels:
    def __init__(self, response: types.EmbedContentResponse) -> None:
        self.response = response
        self.calls: list[dict[str, Any]] = []

    def embed_content(self, **kwargs: Any) -> types.EmbedContentResponse:
        self.calls.append(kwargs)
        return self.response


class FakeEmbedClient:
    def __init__(self, response: types.EmbedContentResponse) -> None:
        self.models = FakeEmbedModels(response)


@pytest.mark.parametrize(
    ("task", "task_type"), [("document", "RETRIEVAL_DOCUMENT"), ("query", "RETRIEVAL_QUERY")]
)
def test_vertex_llm_embed_sends_texts_task_and_dimension(task: Any, task_type: str) -> None:
    fake = FakeEmbedClient(embed_reply([[0.5] * EMBED_DIM, [0.25] * EMBED_DIM]))
    llm = VertexLlm("proj", "global", client=cast(genai.Client, fake))
    result = llm.embed(
        model="gemini-embedding-001",
        texts=["P-1 ボルト", "P-2 ナット"],
        task=task,
        timeout_seconds=150,
    )
    assert len(result.vectors) == 2
    [call] = fake.models.calls
    assert call["model"] == "gemini-embedding-001"
    assert call["contents"] == ["P-1 ボルト", "P-2 ナット"]
    config: types.EmbedContentConfig = call["config"]
    assert config.task_type == task_type
    assert config.output_dimensionality == EMBED_DIM == 768
    assert config.http_options is not None
    assert config.http_options.timeout == 150_000


def test_vertex_llm_embeds_through_the_embedding_location_client() -> None:
    """埋め込みは `embed_location` の client で呼ぶ（生成は `location` の client のまま）。"""
    generate = FakeClient(reply())
    embed = FakeEmbedClient(embed_reply([[0.5] * EMBED_DIM]))
    llm = VertexLlm(
        "proj",
        "global",
        client=cast(genai.Client, generate),
        embed_location="us-central1",
        embed_client=cast(genai.Client, embed),
    )
    llm.embed(model="gemini-embedding-001", texts=["P-1 ボルト"], task="query")
    llm.generate(model="m", prompt="p", images=[], schema=IntakeOutput)
    assert len(embed.models.calls) == 1
    assert len(generate.models.calls) == 1
    assert (llm.location, llm.embed_location) == ("global", "us-central1")


def test_vertex_llm_embed_location_defaults_to_location() -> None:
    llm = VertexLlm("proj", "asia-northeast1")
    assert llm.embed_location == "asia-northeast1"
    assert VertexLlm("proj", "global", embed_location="us-central1").embed_location == "us-central1"


def test_canned_llm_embed_is_deterministic_normalized_and_similar_for_similar_text() -> None:
    llm = CannedLlm()
    texts = ["P-1001 六角ボルト M8x30", "P-1001 六角ボルト M8x30", "六角ボルト M8x30", "ベアリング"]
    result = llm.embed(model="gemini-embedding-001", texts=texts, task="document")
    same, again, similar, other = result.vectors
    assert len(same) == EMBED_DIM
    assert same == again
    assert math.isclose(math.fsum(x * x for x in same), 1.0, rel_tol=1e-9)

    def cos(a: list[float], b: list[float]) -> float:
        return math.fsum(x * y for x, y in zip(a, b, strict=True))

    assert cos(same, similar) > cos(same, other)
    assert result.model == "canned"


def test_canned_order_number_follows_the_document() -> None:
    """注文書ごとに注文番号が変わる（読取の重複の確かめで、2通目以降が止まらない）。同じ書類は同じ
    番号（重複の確かめが働く）。番号の形はいつも同じ（数字4桁）。"""

    def number(image: bytes) -> str:
        out = CannedLlm().generate(model="m", prompt="", images=[image], schema=ExtractionOutput)
        return str(out.value.order_number.value)

    a, b = number(b"page-a"), number(b"page-b")
    assert a != b
    assert number(b"page-a") == a
    assert all(re.fullmatch(r"KK-2026-1203-\d{4}", n) for n in (a, b))
