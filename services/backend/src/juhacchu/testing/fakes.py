"""ポートの fake。テストと架空データ版で使う。本物の外部サービスは呼ばない。"""

from collections import deque
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

from pydantic import BaseModel, ValidationError

from juhacchu.auth.principal import Role
from juhacchu.auth.verifier import Claims, InvalidToken
from juhacchu.contract.firestore_docs import ActivityDoc, MemberDoc, OrderSummaryDoc, StatsDoc
from juhacchu.llm.port import EMBED_DIM, EmbedResult, EmbedTask, LlmOutputError, LlmResult


class InMemoryBlobStore:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, str]] = {}

    def put(self, path: str, data: bytes, content_type: str) -> None:
        self.objects[path] = (data, content_type)

    def get(self, path: str) -> bytes:
        return self.objects[path][0]

    def signed_url(self, path: str, ttl_seconds: int) -> str:
        return f"memory://{path}?ttl={ttl_seconds}"


@dataclass(frozen=True)
class RecordedTask:
    task_name: str
    url_path: str
    payload: dict[str, object]


class RecordingTaskQueue:
    def __init__(self) -> None:
        self.tasks: list[RecordedTask] = []
        self.fail_next = False
        self.fail = False  # True の間はすべて失敗する（Cloud Tasks の障害・キューの一時停止）
        # 使い済みの名前での登録（Cloud Tasks と同じく何もしない）。payload が違えば別の行から
        # 来た登録なので、新しいタスクのつもりが黙って捨てられたことになる（テストで確かめる）
        self.duplicates: list[RecordedTask] = []

    def enqueue(self, *, task_name: str, url_path: str, payload: dict[str, object]) -> None:
        if self.fail:
            raise RuntimeError("enqueue failed (fail)")
        if self.fail_next:
            self.fail_next = False
            raise RuntimeError("enqueue failed (fail_next)")
        if any(t.task_name == task_name for t in self.tasks):
            self.duplicates.append(RecordedTask(task_name, url_path, payload))
            return
        self.tasks.append(RecordedTask(task_name, url_path, payload))

    def tasks_for_stage(self, stage: str) -> list[RecordedTask]:
        return [t for t in self.tasks if t.url_path == f"/internal/tasks/{stage}"]


class RecordingSummaryStore:
    def __init__(self) -> None:
        self.summaries: dict[tuple[UUID, UUID], OrderSummaryDoc] = {}
        self.activities: dict[tuple[UUID, UUID], ActivityDoc] = {}
        self.members: dict[tuple[UUID, str], MemberDoc] = {}
        self.stats: dict[UUID, StatsDoc] = {}
        self.fail = False

    def _check(self) -> None:
        if self.fail:
            raise RuntimeError("summary store down (fail)")

    def put_order_summary(self, tenant_id: UUID, order_id: UUID, doc: OrderSummaryDoc) -> None:
        """FirestoreSummaryStore と同じく、保存済みより古い版では上書きしない。"""
        self._check()
        stored = self.summaries.get((tenant_id, order_id))
        if stored is not None and stored.version > doc.version:
            return
        self.summaries[(tenant_id, order_id)] = doc

    def add_activity(self, tenant_id: UUID, event_id: UUID, doc: ActivityDoc) -> None:
        self._check()
        self.activities[(tenant_id, event_id)] = doc

    def put_member(self, tenant_id: UUID, uid: str, doc: MemberDoc) -> None:
        self._check()
        self.members[(tenant_id, uid)] = doc

    def put_stats(self, tenant_id: UUID, doc: StatsDoc) -> None:
        self._check()
        self.stats[tenant_id] = doc


class FakeIdentityAdmin:
    def __init__(self) -> None:
        self.users: dict[str, str] = {}  # email -> uid
        self.claims: dict[str, tuple[UUID, Role]] = {}
        self.setup_mails: list[str] = []
        self.disabled: set[str] = set()

    def create_or_get_user(self, email: str, display_name: str) -> str:
        if email not in self.users:
            self.users[email] = f"uid-{uuid4().hex[:12]}"
        return self.users[email]

    def set_claims(self, uid: str, tenant_id: UUID, role: Role) -> None:
        self.claims[uid] = (tenant_id, role)

    def send_password_setup(self, email: str) -> None:
        self.setup_mails.append(email)

    def disable_and_revoke(self, uid: str) -> None:
        self.disabled.add(uid)


class FixedClock:
    def __init__(self, start: datetime | None = None) -> None:
        self._now = start or datetime(2026, 12, 1, 0, 0, 0, tzinfo=UTC)

    def now(self) -> datetime:
        return self._now

    def advance(self, seconds: float) -> None:
        self._now += timedelta(seconds=seconds)


@dataclass
class FakeTokenVerifier:
    tokens: dict[str, Claims] = field(default_factory=lambda: {})

    def issue(self, uid: str, tenant_id: UUID | None, role: Role | str | None) -> str:
        token = f"fake-token-{uuid4().hex}"
        self.tokens[token] = {
            "uid": uid,
            "tenantId": str(tenant_id) if tenant_id is not None else None,
            "role": role,
        }
        return token

    def verify(self, token: str) -> Claims:
        try:
            return self.tokens[token]
        except KeyError:
            raise InvalidToken(token) from None


class SimulatedCrash(Exception):
    """`CrashHook` から投げて、worker がその場で落ちた状態を作る。"""


@dataclass(frozen=True)
class LlmCall:
    model: str
    prompt: str
    images: list[bytes]
    schema: type[BaseModel]
    timeout_seconds: float | None


@dataclass(frozen=True)
class EmbedCall:
    model: str
    texts: list[str]
    task: EmbedTask
    timeout_seconds: float | None


class ScriptedLlm:
    """記録した応答を返す Llm。`(model, schema)` ごとに、足した応答（JSON の文字列か例外）を
    順に1つずつ返す。JSON が `schema` に合わなければ、本物と同じく `LlmOutputError` を投げる。
    応答が尽きたら AssertionError（段階の失敗として記録される）。

    埋め込み（`embed`）は、文ごとに台本のベクトル（`add_vectors`）を返す。台本に無い文は
    AssertionError。`add_embed_failure` で足した例外は、その task の呼び出しで順に投げる。
    トークン数は1文あたり `embed_tokens_per_text`（None なら応答に数が無い）。"""

    def __init__(
        self,
        *,
        input_tokens: int = 1000,
        output_tokens: int = 50,
        embed_tokens_per_text: int | None = 10,
    ) -> None:
        self._input_tokens = input_tokens
        self._output_tokens = output_tokens
        self._embed_tokens_per_text = embed_tokens_per_text
        self._script: dict[tuple[str, type[BaseModel]], deque[str | Exception]] = {}
        self._vectors: dict[str, list[float]] = {}
        self._embed_failures: dict[EmbedTask, deque[Exception]] = {}
        self.calls: list[LlmCall] = []
        self.embed_calls: list[EmbedCall] = []

    def add_vectors(self, vectors: Mapping[str, Sequence[float]]) -> None:
        for text, vector in vectors.items():
            if len(vector) != EMBED_DIM:
                raise ValueError(f"vector for {text!r} has {len(vector)} dimensions")
            self._vectors[text] = list(vector)

    def add_embed_failure(self, task: EmbedTask, *errors: Exception) -> None:
        self._embed_failures.setdefault(task, deque()).extend(errors)

    def embed(
        self,
        *,
        model: str,
        texts: Sequence[str],
        task: EmbedTask,
        timeout_seconds: float | None = None,
    ) -> EmbedResult:
        self.embed_calls.append(EmbedCall(model, list(texts), task, timeout_seconds))
        failures = self._embed_failures.get(task)
        if failures:
            raise failures.popleft()
        missing = [t for t in texts if t not in self._vectors]
        if missing:
            raise AssertionError(f"no scripted vector for {missing}")
        return EmbedResult(
            [list(self._vectors[t]) for t in texts],
            model,
            None
            if self._embed_tokens_per_text is None
            else self._embed_tokens_per_text * len(texts),
        )

    def add(self, model: str, schema: type[BaseModel], *responses: str | Exception) -> None:
        self._script.setdefault((model, schema), deque()).extend(responses)

    def generate[T: BaseModel](
        self,
        *,
        model: str,
        prompt: str,
        images: Sequence[bytes],
        schema: type[T],
        timeout_seconds: float | None = None,
    ) -> LlmResult[T]:
        self.calls.append(LlmCall(model, prompt, list(images), schema, timeout_seconds))
        queue = self._script.get((model, schema))
        if not queue:
            raise AssertionError(f"no scripted response for {model} / {schema.__name__}")
        item = queue.popleft()
        if isinstance(item, Exception):
            raise item
        try:
            value = schema.model_validate_json(item)
        except ValidationError as e:
            raise LlmOutputError(f"response does not match {schema.__name__}") from e
        return LlmResult(value, model, self._input_tokens, self._output_tokens)
