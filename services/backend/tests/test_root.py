import time
from pathlib import Path
from typing import Literal
from urllib.parse import unquote

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from juhacchu.adapters.local import LocalBlobStore
from juhacchu.api.app import ApiDeps, create_api
from juhacchu.api.root import create_root
from juhacchu.settings import Settings
from juhacchu.testing.fakes import (
    FakeIdentityAdmin,
    FakeTokenVerifier,
    FixedClock,
    RecordingSummaryStore,
    RecordingTaskQueue,
)


def _client(app: FastAPI) -> httpx.Client:
    return TestClient(app)  # pyright: ignore[reportReturnType]


def _root(
    tmp_path: Path, environment: Literal["local", "prod"], engine: Engine | None = None
) -> tuple[FastAPI, LocalBlobStore]:
    blobs = LocalBlobStore(tmp_path, b"key", "/api")
    deps = ApiDeps(
        engine=engine,
        blobs=blobs,
        tasks=RecordingTaskQueue(),
        summaries=RecordingSummaryStore(),
        identity=FakeIdentityAdmin(),
        clock=FixedClock(),
        verifier=FakeTokenVerifier(),
        settings=Settings(environment=environment),
    )
    return create_root(create_api(deps)), blobs


def test_api_served_under_prefix(tmp_path: Path) -> None:
    app, _ = _root(tmp_path, "local")
    with _client(app) as c:
        assert c.get("/api/health").status_code == 200
        assert c.get("/health").status_code == 404


def test_local_blobs_route_serves_signed_urls(tmp_path: Path) -> None:
    app, blobs = _root(tmp_path, "local")
    blobs.put("t/a.pdf", b"%PDF-1", "application/pdf")
    url = blobs.signed_url("t/a.pdf", 60)
    with _client(app) as c:
        r = c.get(url)
        assert r.status_code == 200 and r.content == b"%PDF-1"
        assert r.headers["content-type"] == "application/pdf"
        assert c.get(url.replace("sig=", "sig=0")).status_code == 404
        assert c.get("/api/local-blobs/t/a.pdf").status_code == 404
        assert c.get(url.replace("sig=", "sig=\u00e9")).status_code == 404


def test_local_blobs_route_rejects_signed_traversal_paths(tmp_path: Path) -> None:
    app, blobs = _root(tmp_path / "root", "local")
    (tmp_path / "secret.txt").write_bytes(b"secret")
    with _client(app) as c:
        for path in ("..%2Fsecret.txt", "t/..%2F..%2Fsecret.txt", f"%2F{tmp_path}/secret.txt"):
            decoded = unquote(path)
            exp = int(time.time()) + 60
            sig = blobs._sign(decoded, exp)  # pyright: ignore[reportPrivateUsage]
            r = c.get(f"/api/local-blobs/{path}?exp={exp}&sig={sig}")
            assert r.status_code == 404, path
            assert b"secret" not in r.content


def test_local_blobs_route_only_in_local(tmp_path: Path) -> None:
    app, blobs = _root(tmp_path, "prod")
    blobs.put("t/a.pdf", b"x", "application/pdf")
    with _client(app) as c:
        assert c.get(blobs.signed_url("t/a.pdf", 60)).status_code == 404
        assert c.get("/api/health").status_code == 200


def test_local_blobs_route_absent_in_prod_even_with_valid_signature(tmp_path: Path) -> None:
    app, blobs = _root(tmp_path, "prod")
    blobs.put("t/a.pdf", b"x", "application/pdf")
    with _client(app) as c:
        assert c.get(blobs.signed_url("t/a.pdf", 60)).status_code == 404
    assert all("local-blobs" not in getattr(r, "path", "") for r in app.routes)
