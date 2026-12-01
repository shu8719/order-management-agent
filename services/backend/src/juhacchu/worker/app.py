from dataclasses import dataclass

from fastapi import FastAPI
from sqlalchemy import Engine

from juhacchu.ports import BlobStore, Clock, SummaryStore, TaskQueue
from juhacchu.settings import Settings


@dataclass
class WorkerDeps:
    engine: Engine | None
    blobs: BlobStore
    tasks: TaskQueue
    summaries: SummaryStore
    clock: Clock
    settings: Settings


def create_worker(deps: WorkerDeps) -> FastAPI:
    app = FastAPI(title="juhacchu worker")
    app.state.deps = deps

    @app.get("/health")
    def health() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok"}

    return app
