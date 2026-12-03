"""Vertex AI の Gemini を呼ぶ Llm。認証は Cloud Run のサービスアカウント（ADC）。テストでは使わない
（応答の読み取り `parse_response` だけを、組み立てた応答で確かめる）。"""

from collections.abc import Sequence

from google import genai
from google.genai import types
from pydantic import BaseModel, ValidationError

from juhacchu.llm.port import LlmOutputError, LlmResult

# 最後まで書き終えた応答だけを使う（SAFETY・MAX_TOKENS 等で止まった応答は使わない）
_FINISHED = {types.FinishReason.STOP}


class VertexLlm:
    def __init__(self, project: str, location: str, client: genai.Client | None = None) -> None:
        self.project = project
        self.location = location
        # client を作るだけでは通信しない（認証は最初の呼び出しのとき）
        self._client = client or genai.Client(vertexai=True, project=project, location=location)

    def generate[T: BaseModel](
        self,
        *,
        model: str,
        prompt: str,
        images: Sequence[bytes],
        schema: type[T],
        timeout_seconds: float | None = None,
    ) -> LlmResult[T]:
        parts = [types.Part.from_bytes(data=image, mime_type="image/png") for image in images]
        parts.append(types.Part.from_text(text=prompt))
        response = self._client.models.generate_content(
            model=model,
            contents=types.Content(role="user", parts=parts),
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                response_schema=schema,
                http_options=(
                    types.HttpOptions(timeout=int(timeout_seconds * 1000))  # ミリ秒
                    if timeout_seconds is not None
                    else None
                ),
            ),
        )
        return parse_response(response, schema, model)


def parse_response[T: BaseModel](
    response: types.GenerateContentResponse, schema: type[T], model: str
) -> LlmResult[T]:
    """応答を `schema` の型で読む。使えない応答は `LlmOutputError`。"""
    feedback = response.prompt_feedback
    if feedback is not None and feedback.block_reason is not None:
        raise LlmOutputError(f"prompt blocked: {feedback.block_reason.name}")
    if not response.candidates:
        raise LlmOutputError("no candidates")
    candidate = response.candidates[0]
    finish = candidate.finish_reason
    if finish is not None and finish not in _FINISHED:
        raise LlmOutputError(f"generation stopped: {finish.name}")
    parts = candidate.content.parts if candidate.content is not None else None
    text = "".join(p.text for p in parts or [] if p.text and not p.thought)
    if not text.strip():
        raise LlmOutputError("empty response")
    try:
        value = schema.model_validate_json(text)
    except ValidationError as e:
        raise LlmOutputError(f"response does not match {schema.__name__}") from e
    usage = response.usage_metadata
    input_tokens = (usage.prompt_token_count or 0) if usage else 0
    # 考えた分（thoughts）も出力として課金される
    output_tokens = (
        (usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0) if usage else 0
    )
    return LlmResult(value, response.model_version or model, input_tokens, output_tokens)
