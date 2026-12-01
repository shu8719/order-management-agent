from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, cast
from uuid import UUID

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import Engine, text

from juhacchu.api.app import ApiDeps
from juhacchu.auth.principal import Role
from juhacchu.documents.validate import UploadRejected, render_pages, validate_upload
from juhacchu.testing.fakes import FakeTokenVerifier, InMemoryBlobStore

FIX = Path(__file__).parent / "fixtures"
PDF = (FIX / "order.pdf").read_bytes()
TWO = (FIX / "two_pages.pdf").read_bytes()
TIFF = (FIX / "order.tiff").read_bytes()

MakeTenant = Callable[[str], UUID]
MakeUser = Callable[..., str]


@pytest.fixture
def blobs(api_app: FastAPI) -> InMemoryBlobStore:
    return cast("InMemoryBlobStore", cast("ApiDeps", api_app.state.deps).blobs)


@pytest.fixture
def make_headers(
    verifier: FakeTokenVerifier, make_user: MakeUser
) -> Callable[[UUID, Role], dict[str, str]]:
    def make(tenant: UUID, role: Role = "approver") -> dict[str, str]:
        uid = make_user(tenant, role)
        return {"Authorization": f"Bearer {verifier.issue(uid, tenant, role)}"}

    return make


@pytest.fixture
def tenant_a(make_tenant: MakeTenant) -> UUID:
    return make_tenant("A")


@pytest.fixture
def ha(tenant_a: UUID, make_headers: Callable[[UUID, Role], dict[str, str]]) -> dict[str, str]:
    return make_headers(tenant_a, "approver")


def post(
    client: httpx.Client,
    headers: dict[str, str],
    data: bytes,
    name: str = "o.pdf",
    ctype: str = "application/pdf",
) -> httpx.Response:
    return client.post("/documents", files={"file": (name, data, ctype)}, headers=headers)


def count(engine: Engine, table: str, tenant: UUID) -> int:
    with engine.connect() as c:
        return c.execute(
            text(f"SELECT count(*) FROM {table} WHERE tenant_id = :t"),  # noqa: S608
            {"t": tenant},
        ).scalar_one()


def test_upload_pdf_creates_document_order_and_task(
    api_client: httpx.Client,
    ha: dict[str, str],
    tenant_a: UUID,
    blobs: InMemoryBlobStore,
    operator_engine: Engine,
) -> None:
    r = post(api_client, ha, PDF)
    assert r.status_code == 201
    body = r.json()
    assert body["receipt_no"] == 1 and body["duplicate"] is False
    with operator_engine.connect() as c:
        order = c.execute(
            text("SELECT stage, status, version FROM orders WHERE id = :i"),
            {"i": body["order_id"]},
        ).one()
        outbox = c.execute(
            text(
                "SELECT kind, stage, attempt, task_name, payload FROM outbox"
                " WHERE tenant_id = :t ORDER BY created_at, kind DESC"
            ),
            {"t": tenant_a},
        ).all()
    assert tuple(order) == ("intake", "queued", 1)
    base = f"tenants/{tenant_a}/documents/{body['document_id']}"
    assert set(blobs.objects) >= {f"{base}/original.pdf", f"{base}/pages/1.png"}
    assert blobs.objects[f"{base}/pages/1.png"][0].startswith(b"\x89PNG")
    assert {(o.kind, o.stage, o.attempt) for o in outbox} == {
        ("task", "intake", 1),
        ("summary", None, None),
        ("activity", None, None),
    }
    assert len(outbox) == 3
    task = next(o for o in outbox if o.kind == "task")
    assert task.task_name == f"{body['order_id']}-intake-1"


def test_receipt_no_increments_per_tenant(
    api_client: httpx.Client,
    ha: dict[str, str],
    make_tenant: MakeTenant,
    make_headers: Callable[[UUID, Role], dict[str, str]],
) -> None:
    hb = make_headers(make_tenant("B"), "admin")
    assert post(api_client, ha, PDF).json()["receipt_no"] == 1
    assert post(api_client, ha, TWO).json()["receipt_no"] == 2
    assert post(api_client, hb, PDF).json()["receipt_no"] == 1


def test_same_file_twice_returns_existing_order(
    api_client: httpx.Client, ha: dict[str, str], tenant_a: UUID, operator_engine: Engine
) -> None:
    first = post(api_client, ha, PDF)
    second = post(api_client, ha, PDF)
    assert second.status_code == 200
    assert second.json()["duplicate"] is True
    assert second.json()["order_id"] == first.json()["order_id"]
    assert second.json()["receipt_no"] == 1
    assert count(operator_engine, "orders", tenant_a) == 1


def test_concurrent_duplicate_upload_creates_one_order(
    api_client: httpx.Client, ha: dict[str, str], tenant_a: UUID, operator_engine: Engine
) -> None:
    with ThreadPoolExecutor(4) as ex:
        futures = [ex.submit(post, api_client, ha, PDF) for _ in range(4)]
        results = [f.result() for f in futures]
    assert sorted(r.status_code for r in results) == [200, 200, 200, 201]
    assert len({r.json()["order_id"] for r in results}) == 1
    assert count(operator_engine, "orders", tenant_a) == 1
    assert count(operator_engine, "documents", tenant_a) == 1
    assert count(operator_engine, "outbox", tenant_a) == 3
    with operator_engine.connect() as c:
        nxt = c.execute(
            text("SELECT next_receipt_no FROM tenants WHERE id = :t"), {"t": tenant_a}
        ).scalar_one()
    assert nxt == 2


@pytest.mark.parametrize("name", ["encrypted.pdf", "broken.pdf"])
def test_rejects_encrypted_or_broken_pdf(
    name: str,
    api_client: httpx.Client,
    ha: dict[str, str],
    tenant_a: UUID,
    blobs: InMemoryBlobStore,
    operator_engine: Engine,
) -> None:
    r = post(api_client, ha, (FIX / name).read_bytes())
    assert r.status_code == 400
    assert r.json() == {"code": "unreadable_pdf"}
    assert blobs.objects == {}
    for table in ("documents", "orders", "outbox"):
        assert count(operator_engine, table, tenant_a) == 0


def test_rejects_over_20mb(api_client: httpx.Client, ha: dict[str, str]) -> None:
    r = post(api_client, ha, PDF + b"\0" * (20 * 1024 * 1024))
    assert r.status_code == 400 and r.json()["code"] == "too_large"


def test_rejects_31_pages(api_client: httpx.Client, ha: dict[str, str]) -> None:
    import io

    import pypdfium2 as pdfium  # pyright: ignore[reportMissingTypeStubs]

    doc: Any = pdfium.PdfDocument.new()
    for _ in range(31):
        doc.new_page(50, 50)
    buf = io.BytesIO()
    doc.save(buf)
    r = post(api_client, ha, buf.getvalue())
    assert r.status_code == 400 and r.json()["code"] == "too_many_pages"


def test_rejects_text_file_renamed_to_pdf(api_client: httpx.Client, ha: dict[str, str]) -> None:
    r = post(api_client, ha, (FIX / "not_image.txt").read_bytes(), "o.pdf", "application/pdf")
    assert r.status_code == 400 and r.json()["code"] == "unsupported_type"


def test_rejects_empty(api_client: httpx.Client, ha: dict[str, str]) -> None:
    r = post(api_client, ha, b"")
    assert r.status_code == 400 and r.json()["code"] == "empty"


def test_png_renamed_to_pdf_is_accepted_by_content(
    api_client: httpx.Client, ha: dict[str, str], tenant_a: UUID, blobs: InMemoryBlobStore
) -> None:
    r = post(api_client, ha, (FIX / "order.png").read_bytes(), "o.pdf")
    assert r.status_code == 201
    assert f"tenants/{tenant_a}/documents/{r.json()['document_id']}/original.png" in blobs.objects


def test_tiff_multi_page_renders_each_page(
    api_client: httpx.Client, ha: dict[str, str], tenant_a: UUID, blobs: InMemoryBlobStore
) -> None:
    r = post(api_client, ha, TIFF, "o.tiff", "image/tiff")
    assert r.status_code == 201
    base = f"tenants/{tenant_a}/documents/{r.json()['document_id']}"
    assert {f"{base}/pages/1.png", f"{base}/pages/2.png"} <= set(blobs.objects)


def test_validate_and_render_units() -> None:
    d = validate_upload(TWO)
    assert (d.kind, d.page_count) == ("pdf", 2)
    assert len(render_pages(TWO, "pdf")) == 2
    with pytest.raises(UploadRejected) as e:
        validate_upload(b"x", max_bytes=0)
    assert e.value.code == "too_large"


def test_viewer_cannot_upload(
    api_client: httpx.Client, tenant_a: UUID, make_headers: Callable[[UUID, Role], dict[str, str]]
) -> None:
    r = post(api_client, make_headers(tenant_a, "viewer"), PDF)
    assert r.status_code == 403
