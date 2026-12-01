from collections.abc import Iterator

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from juhacchu.api.app import ApiDeps, create_api
from juhacchu.settings import Settings
from juhacchu.testing.fakes import (
    FakeIdentityAdmin,
    FakeTokenVerifier,
    FixedClock,
    InMemoryBlobStore,
    RecordingSummaryStore,
    RecordingTaskQueue,
)
from juhacchu.worker.app import WorkerDeps, create_worker


@pytest.fixture
def settings() -> Settings:
    return Settings()


@pytest.fixture
def api_app(settings: Settings) -> FastAPI:
    deps = ApiDeps(
        engine=None,
        blobs=InMemoryBlobStore(),
        tasks=RecordingTaskQueue(),
        summaries=RecordingSummaryStore(),
        identity=FakeIdentityAdmin(),
        clock=FixedClock(),
        verifier=FakeTokenVerifier(),
        settings=settings,
    )
    return create_api(deps)


@pytest.fixture
def api_client(api_app: FastAPI) -> Iterator[httpx.Client]:
    with TestClient(api_app) as client:
        yield client


@pytest.fixture
def worker_client(settings: Settings) -> Iterator[httpx.Client]:
    deps = WorkerDeps(
        engine=None,
        blobs=InMemoryBlobStore(),
        tasks=RecordingTaskQueue(),
        summaries=RecordingSummaryStore(),
        clock=FixedClock(),
        settings=settings,
    )
    with TestClient(create_worker(deps)) as client:
        yield client
