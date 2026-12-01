from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Annotated
from uuid import UUID

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import Engine

from juhacchu.pipeline.handlers import PASSTHROUGH_HANDLERS, StageHandler
from juhacchu.pipeline.runner import run_stage
from juhacchu.pipeline.stages import Stage
from juhacchu.ports import BlobStore, Clock, SummaryStore, TaskQueue
from juhacchu.settings import Settings


def _passthrough_handlers() -> Mapping[Stage, StageHandler]:
    return dict(PASSTHROUGH_HANDLERS)


@dataclass
class WorkerDeps:
    engine: Engine | None
    blobs: BlobStore
    tasks: TaskQueue
    summaries: SummaryStore
    clock: Clock
    settings: Settings
    handlers: Mapping[Stage, StageHandler] = field(default_factory=_passthrough_handlers)


class StageTask(BaseModel):
    tenant_id: UUID
    order_id: UUID
    stage: Stage


# busy・retry は 503 を返し、Cloud Tasks に後から再配信させる。ほかは 200 で終える。
_RETRY_LATER = {"busy", "retry"}


def create_worker(deps: WorkerDeps) -> FastAPI:
    app = FastAPI(title="juhacchu worker")
    app.state.deps = deps

    @app.get("/health")
    def health() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok"}

    @app.post("/internal/tasks/{stage}")
    def run_task(  # pyright: ignore[reportUnusedFunction]
        stage: Stage,
        task: StageTask,
        retry_count: Annotated[int, Header(alias="X-CloudTasks-TaskRetryCount")] = 0,
    ) -> JSONResponse:
        if task.stage != stage:
            raise HTTPException(status_code=422, detail="stage in path and body differ")
        outcome = run_stage(
            deps,
            tenant_id=task.tenant_id,
            order_id=task.order_id,
            stage=stage,
            retry_count=retry_count,
            max_attempts=deps.settings.max_task_attempts,
        )
        status = 503 if outcome in _RETRY_LATER else 200
        return JSONResponse({"outcome": outcome}, status_code=status)

    return app
