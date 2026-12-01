from dataclasses import dataclass
from typing import NoReturn
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, UploadFile
from fastapi.responses import PlainTextResponse
from sqlalchemy import Engine

from juhacchu.auth.verifier import TokenVerifier
from juhacchu.contract.api_schemas import (
    ApplyImportRequest,
    ApproveRequest,
    ApproveResponse,
    BatchApproveRequest,
    BatchApproveResponse,
    CustomerOut,
    DocumentUploadResponse,
    ExportOut,
    InventoryImportDraft,
    InventoryItemOut,
    InviteRequest,
    OrderDetail,
    OrderListResponse,
    ProductOut,
    RejectRequest,
    TenantSettings,
    UserOut,
)
from juhacchu.ports import BlobStore, Clock, IdentityAdmin, SummaryStore, TaskQueue
from juhacchu.settings import Settings


@dataclass
class ApiDeps:
    engine: Engine | None
    blobs: BlobStore
    tasks: TaskQueue
    summaries: SummaryStore
    identity: IdentityAdmin
    clock: Clock
    verifier: TokenVerifier
    settings: Settings


def _not_implemented() -> NoReturn:
    raise HTTPException(status_code=501, detail="not implemented")


def create_api(deps: ApiDeps) -> FastAPI:
    app = FastAPI(title="juhacchu api", version="1")
    app.state.deps = deps

    @app.get("/health")
    def health() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok"}

    @app.post("/documents", response_model=DocumentUploadResponse)
    def upload_document(file: UploadFile) -> DocumentUploadResponse:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.get("/orders", response_model=OrderListResponse)
    def list_orders(  # pyright: ignore[reportUnusedFunction]
        status: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
        q: str | None = None,
        page: int = Query(1, ge=1),
    ) -> OrderListResponse:
        _not_implemented()

    # 固定パスは `{order_id}` より先に登録する
    @app.post("/orders/approve-batch", response_model=BatchApproveResponse)
    def approve_batch(body: BatchApproveRequest) -> BatchApproveResponse:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.get("/orders/{order_id}", response_model=OrderDetail)
    def get_order(order_id: UUID) -> OrderDetail:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.post("/orders/{order_id}/approve", response_model=ApproveResponse)
    def approve_order(order_id: UUID, body: ApproveRequest) -> ApproveResponse:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.post("/orders/{order_id}/reject", response_model=OrderDetail)
    def reject_order(order_id: UUID, body: RejectRequest) -> OrderDetail:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.post("/orders/{order_id}/retry", response_model=OrderDetail)
    def retry_order(order_id: UUID) -> OrderDetail:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.post("/exports", response_model=ExportOut)
    def create_export() -> ExportOut:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.get("/exports", response_model=list[ExportOut])
    def list_exports() -> list[ExportOut]:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.get("/exports/{export_id}.csv", response_class=PlainTextResponse)
    def download_export(export_id: UUID) -> PlainTextResponse:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.get("/products", response_model=list[ProductOut])
    def list_products() -> list[ProductOut]:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.put("/products", response_model=list[ProductOut])
    def put_products(body: list[ProductOut]) -> list[ProductOut]:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.get("/inventory", response_model=list[InventoryItemOut])
    def list_inventory() -> list[InventoryItemOut]:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.put("/inventory", response_model=list[InventoryItemOut])
    def put_inventory(body: list[InventoryItemOut]) -> list[InventoryItemOut]:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.get("/customers", response_model=list[CustomerOut])
    def list_customers() -> list[CustomerOut]:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.put("/customers", response_model=list[CustomerOut])
    def put_customers(body: list[CustomerOut]) -> list[CustomerOut]:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.post("/inventory/imports", response_model=InventoryImportDraft)
    def create_inventory_import(file: UploadFile) -> InventoryImportDraft:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.get("/inventory/imports/{import_id}", response_model=InventoryImportDraft)
    def get_inventory_import(import_id: UUID) -> InventoryImportDraft:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.post("/inventory/imports/{import_id}/apply", response_model=InventoryImportDraft)
    def apply_inventory_import(import_id: UUID, body: ApplyImportRequest) -> InventoryImportDraft:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.get("/settings", response_model=TenantSettings)
    def get_settings() -> TenantSettings:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.put("/settings", response_model=TenantSettings)
    def put_settings(body: TenantSettings) -> TenantSettings:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.post("/users/invite", response_model=UserOut)
    def invite_user(body: InviteRequest) -> UserOut:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    @app.post("/users/{uid}/deactivate", response_model=UserOut)
    def deactivate_user(uid: str) -> UserOut:  # pyright: ignore[reportUnusedFunction]
        _not_implemented()

    return app
