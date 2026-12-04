import logging
from dataclasses import dataclass
from datetime import date
from typing import Annotated
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import Engine, case, select

from juhacchu.auth.principal import Principal, parse_role, require_role
from juhacchu.auth.verifier import TokenVerifier
from juhacchu.contract.api_schemas import (
    ApplyImportRequest,
    ApproveRequest,
    ApproveResponse,
    BatchApproveRequest,
    BatchApproveResponse,
    ConflictResponse,
    CustomerIn,
    CustomerOut,
    DiscardImportRequest,
    DocumentUploadResponse,
    ErrorOut,
    ExportOut,
    ExportStatusOut,
    ImportRejectedResponse,
    InventoryEdit,
    InventoryImportDraft,
    InventoryItemOut,
    InviteRequest,
    OrderDetail,
    OrderListResponse,
    PageImage,
    ProductIn,
    ProductOut,
    RejectRequest,
    RowErrorsOut,
    TenantSettings,
    UploadErrorResponse,
    UserOut,
)
from juhacchu.db.engine import tenant_session
from juhacchu.db.models import Customer, Export, Product, User
from juhacchu.documents.ingest import ingest_document
from juhacchu.documents.validate import UploadRejected
from juhacchu.exports import csv as exports_csv
from juhacchu.inventory import imports as inventory_imports
from juhacchu.inventory.parse import MAX_BYTES as IMPORT_MAX_BYTES
from juhacchu.inventory.parse import ParseRejected
from juhacchu.masters import service as masters_service
from juhacchu.orders import actions as order_actions
from juhacchu.orders import query as orders_query
from juhacchu.orders.edits import InvalidEdit
from juhacchu.orders.query import DateOutOfRange, UnknownStatus, parse_statuses
from juhacchu.pipeline.outbox import dispatch_outbox
from juhacchu.ports import BlobStore, Clock, IdentityAdmin, SummaryStore, TaskQueue
from juhacchu.settings import Settings
from juhacchu.tenants.settings import InvalidSettings, load_settings, save_settings
from juhacchu.users import service as users_service

logger = logging.getLogger(__name__)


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


# 設計書9章の「権限」の列。会社と役割はトークンと users の行から決める（auth.dependencies）。
Viewer = Annotated[Principal, Depends(require_role("viewer"))]
Approver = Annotated[Principal, Depends(require_role("approver"))]
Admin = Annotated[Principal, Depends(require_role("admin"))]


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code, content=ErrorOut(code=code, message=message).model_dump()
    )


def _conflict_or_upstream(e: Exception) -> JSONResponse:
    if isinstance(e, users_service.UserConflict):
        return _error(409, "conflict", "この利用者は招待できません。")
    if isinstance(e, users_service.LastAdminError):
        return _error(409, "last_admin", "最後の管理者は変更できません。")
    return _error(
        502, "upstream_failure", "外部サービスへの反映に失敗しました。もう一度お試しください。"
    )


def _conflict(e: order_actions.Conflict) -> JSONResponse:
    body = ConflictResponse(code=e.code, current_version=e.current_version)
    return JSONResponse(status_code=409, content=body.model_dump())


# 承認・差し戻し・再実行の 409 は、`ConflictResponse` を本文にして返す
_CONFLICT: dict[int | str, dict[str, object]] = {409: {"model": ConflictResponse}}


def _dispatch_order(deps: ApiDeps, tenant_id: UUID, order_id: UUID) -> None:
    """注文の outbox（タスク・要約・活動）をすぐ送る。失敗しても見回りが送り直す。"""
    assert deps.engine is not None
    try:
        dispatch_outbox(
            deps.engine,
            deps.tasks,
            deps.summaries,
            tenant_id=tenant_id,
            order_id=order_id,
            now=deps.clock.now(),
        )
    except Exception:
        logger.exception("outbox dispatch failed (order %s); the sweeper will retry", order_id)


def _export_out(e: Export) -> ExportOut:
    return ExportOut(
        id=e.id,
        created_at=e.created_at,
        encoding=e.encoding,  # pyright: ignore[reportArgumentType]  # DB の CHECK が保証
        order_count=e.order_count,
        reflected_in_import_id=e.reflected_in_import_id,
    )


# 一覧の PUT の 422 は、行の位置付き（loc = ["body", 行の位置, 項目名]）
_ROW_ERRORS: dict[int | str, dict[str, object]] = {422: {"model": RowErrorsOut}}


def create_api(deps: ApiDeps) -> FastAPI:
    app = FastAPI(title="juhacchu api", version="1")
    app.state.deps = deps

    @app.exception_handler(RequestValidationError)
    def _validation_error(  # pyright: ignore[reportUnusedFunction]
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # 入力値（inf など JSON にできない値を含みうる）は返さない
        errors = [{"loc": e["loc"], "msg": e["msg"], "type": e["type"]} for e in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": errors})

    @app.exception_handler(masters_service.RowErrors)
    def _row_errors(  # pyright: ignore[reportUnusedFunction]
        request: Request, exc: masters_service.RowErrors
    ) -> JSONResponse:
        return JSONResponse(
            status_code=422, content={"detail": [e.as_detail() for e in exc.errors]}
        )

    def _engine() -> Engine:
        if deps.engine is None:
            raise RuntimeError("ApiDeps.engine is not configured")
        return deps.engine

    @app.get("/health")
    def health() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok"}

    @app.post(
        "/documents",
        response_model=DocumentUploadResponse,
        status_code=201,
        responses={200: {"model": DocumentUploadResponse}, 400: {"model": UploadErrorResponse}},
    )
    def upload_document(  # pyright: ignore[reportUnusedFunction]
        principal: Approver, file: UploadFile, response: Response
    ) -> DocumentUploadResponse | JSONResponse:
        if deps.engine is None:
            raise RuntimeError("ApiDeps.engine is not configured")
        # 20MB を超えて読まない（超過は too_large で検証が落とす）
        data = file.file.read(20 * 1024 * 1024 + 1)
        try:
            result = ingest_document(
                deps.engine,
                deps.blobs,
                tenant_id=principal.tenant_id,
                data=data,
                filename=file.filename or "",
                source="upload",
                now=deps.clock.now(),
            )
        except UploadRejected as e:
            return JSONResponse(status_code=400, content={"code": e.code})
        if result.duplicate:
            response.status_code = 200
        else:
            _dispatch_order(deps, principal.tenant_id, result.order_id)
        return result

    @app.get("/orders", response_model=OrderListResponse)
    def list_orders(  # pyright: ignore[reportUnusedFunction]
        principal: Viewer,
        status: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        q: str | None = None,
        page: int = Query(1, ge=1),
    ) -> OrderListResponse:
        try:
            statuses = parse_statuses(status)
        except UnknownStatus:
            raise HTTPException(status_code=422, detail="unknown status") from None
        try:
            with tenant_session(_engine(), principal.tenant_id) as session:
                result = orders_query.list_orders(
                    session,
                    statuses=statuses,
                    date_from=date_from,
                    date_to=date_to,
                    q=q,
                    page=page,
                )
        except DateOutOfRange:
            raise HTTPException(status_code=422, detail="date out of range") from None
        return OrderListResponse(
            items=result.items,
            total=result.total,
            page=page,
            page_size=orders_query.PAGE_SIZE,
            counts=result.counts,
        )

    def _page_images(order_id: UUID, paths: list[str]) -> list[PageImage]:
        """ページ画像の署名付き URL。署名に失敗したら記録して空にする（操作は確定済みのことがある
        ので 500 にしない。画面は原本なしで内容を出せる）。"""
        try:
            return [
                PageImage(page_no=n, url=deps.blobs.signed_url(path, ttl_seconds=900))
                for n, path in enumerate(paths, start=1)
            ]
        except Exception:
            logger.exception("signing page urls failed (order %s); returning no pages", order_id)
            return []

    def _order_detail(tenant_id: UUID, order_id: UUID) -> OrderDetail:
        """注文の詳細。DB を読むトランザクションを閉じてから、ページ画像の URL を署名する。"""
        with tenant_session(_engine(), tenant_id) as session:
            data = orders_query.get_order_detail(session, order_id, deps.clock.now())
        if data is None:
            raise HTTPException(status_code=404, detail="not found")
        pages = _page_images(order_id, data.page_paths)
        return data.detail.model_copy(update={"pages": pages})

    # 固定パスは `{order_id}` より先に登録する
    @app.post("/orders/approve-batch", response_model=BatchApproveResponse)
    def approve_batch(principal: Approver, body: BatchApproveRequest) -> BatchApproveResponse:  # pyright: ignore[reportUnusedFunction]
        result = order_actions.approve_batch(_engine(), principal, body, deps.clock.now())
        for order_id in result.confirmed:
            _dispatch_order(deps, principal.tenant_id, order_id)
        return result

    @app.get("/orders/{order_id}", response_model=OrderDetail)
    def get_order(principal: Viewer, order_id: UUID) -> OrderDetail:  # pyright: ignore[reportUnusedFunction]
        return _order_detail(principal.tenant_id, order_id)

    @app.post("/orders/{order_id}/approve", response_model=ApproveResponse, responses=_CONFLICT)
    def approve_order(  # pyright: ignore[reportUnusedFunction]
        principal: Approver, order_id: UUID, body: ApproveRequest
    ) -> ApproveResponse | JSONResponse:
        try:
            with tenant_session(_engine(), principal.tenant_id) as session:
                outcome = order_actions.approve(
                    session, principal, order_id, body, deps.clock.now()
                )
        except order_actions.OrderNotFound:
            raise HTTPException(status_code=404, detail="not found") from None
        except order_actions.Conflict as e:
            return _conflict(e)
        except InvalidEdit as e:
            raise HTTPException(status_code=422, detail=str(e)) from None
        _dispatch_order(deps, principal.tenant_id, order_id)
        return ApproveResponse(outcome=outcome, order=_order_detail(principal.tenant_id, order_id))

    @app.post("/orders/{order_id}/reject", response_model=OrderDetail, responses=_CONFLICT)
    def reject_order(  # pyright: ignore[reportUnusedFunction]
        principal: Approver, order_id: UUID, body: RejectRequest
    ) -> OrderDetail | JSONResponse:
        try:
            with tenant_session(_engine(), principal.tenant_id) as session:
                order_actions.reject(session, principal, order_id, body, deps.clock.now())
        except order_actions.EmptyReason:
            raise HTTPException(status_code=422, detail="reason is empty") from None
        except order_actions.OrderNotFound:
            raise HTTPException(status_code=404, detail="not found") from None
        except order_actions.Conflict as e:
            return _conflict(e)
        _dispatch_order(deps, principal.tenant_id, order_id)
        return _order_detail(principal.tenant_id, order_id)

    @app.post("/orders/{order_id}/retry", response_model=OrderDetail, responses=_CONFLICT)
    def retry_order(principal: Approver, order_id: UUID) -> OrderDetail | JSONResponse:  # pyright: ignore[reportUnusedFunction]
        try:
            with tenant_session(_engine(), principal.tenant_id) as session:
                order_actions.retry(session, principal, order_id, deps.clock.now())
        except order_actions.OrderNotFound:
            raise HTTPException(status_code=404, detail="not found") from None
        except order_actions.Conflict as e:
            return _conflict(e)
        _dispatch_order(deps, principal.tenant_id, order_id)
        return _order_detail(principal.tenant_id, order_id)

    @app.post("/exports", response_model=ExportOut, responses=_CONFLICT)
    def create_export(principal: Approver) -> ExportOut | JSONResponse:  # pyright: ignore[reportUnusedFunction]
        try:
            with tenant_session(_engine(), principal.tenant_id) as session:
                export = exports_csv.create_export(
                    session, principal.tenant_id, principal.uid, deps.clock.now()
                )
                return _export_out(export)
        except exports_csv.NothingToExport:
            body = ConflictResponse(code="nothing_to_export", current_version=None)
            return JSONResponse(status_code=409, content=body.model_dump())

    @app.get("/exports", response_model=ExportStatusOut)
    def list_exports(principal: Approver) -> ExportStatusOut:  # pyright: ignore[reportUnusedFunction]
        with tenant_session(_engine(), principal.tenant_id) as session:
            items = session.scalars(
                select(Export).order_by(Export.created_at.desc(), Export.id).limit(50)
            ).all()
            return ExportStatusOut(
                pending_count=exports_csv.pending_count(session),
                items=[_export_out(e) for e in items],
            )

    @app.get(
        "/exports/{export_id}.csv",
        response_class=Response,
        responses={
            200: {"content": {"text/csv": {"schema": {"type": "string", "format": "binary"}}}}
        },
    )
    def download_export(principal: Approver, export_id: UUID) -> Response:  # pyright: ignore[reportUnusedFunction]
        with tenant_session(_engine(), principal.tenant_id) as session:
            export = session.get(Export, export_id)
            if export is None:
                raise HTTPException(status_code=404, detail="not found")
            filename = exports_csv.export_filename(export)
            return Response(
                content=exports_csv.render_csv(export),
                media_type=exports_csv.content_type(export),
                headers={"Content-Disposition": f'attachment; filename="{filename}"'},
            )

    @app.get("/products", response_model=list[ProductOut])
    def list_products(principal: Viewer) -> list[ProductOut]:  # pyright: ignore[reportUnusedFunction]
        with tenant_session(_engine(), principal.tenant_id) as session:
            rows = session.scalars(select(Product).order_by(Product.code)).all()
            return [
                ProductOut(
                    id=p.id,
                    code=p.code,
                    name=p.name,
                    unit=p.unit,
                    unit_price=p.unit_price,
                    kind=p.kind,  # pyright: ignore[reportArgumentType]  # DB の CHECK が保証
                    lead_time_days=p.lead_time_days,
                )
                for p in rows
            ]

    @app.put("/products", responses=_ROW_ERRORS, response_model=list[ProductOut])
    def put_products(principal: Admin, body: list[ProductIn]) -> list[ProductOut]:  # pyright: ignore[reportUnusedFunction]
        with tenant_session(_engine(), principal.tenant_id) as session:
            masters_service.put_products(session, principal.tenant_id, body)
        return list_products(principal)

    @app.get("/inventory", response_model=list[InventoryItemOut])
    def list_inventory(principal: Viewer) -> list[InventoryItemOut]:  # pyright: ignore[reportUnusedFunction]
        with tenant_session(_engine(), principal.tenant_id) as session:
            return masters_service.list_inventory(session, deps.clock.now())

    @app.put("/inventory", responses=_ROW_ERRORS, response_model=list[InventoryItemOut])
    def put_inventory(principal: Admin, body: list[InventoryEdit]) -> list[InventoryItemOut]:  # pyright: ignore[reportUnusedFunction]
        now = deps.clock.now()
        with tenant_session(_engine(), principal.tenant_id) as session:
            masters_service.put_inventory(session, principal.tenant_id, body, now)
        return list_inventory(principal)

    @app.get("/customers", response_model=list[CustomerOut])
    def list_customers(principal: Viewer) -> list[CustomerOut]:  # pyright: ignore[reportUnusedFunction]
        with tenant_session(_engine(), principal.tenant_id) as session:
            rows = session.scalars(select(Customer).order_by(Customer.code)).all()
            return [
                CustomerOut(id=c.id, code=c.code, name=c.name, fax=c.fax, email=c.email)
                for c in rows
            ]

    @app.put("/customers", responses=_ROW_ERRORS, response_model=list[CustomerOut])
    def put_customers(principal: Admin, body: list[CustomerIn]) -> list[CustomerOut]:  # pyright: ignore[reportUnusedFunction]
        with tenant_session(_engine(), principal.tenant_id) as session:
            masters_service.put_customers(session, principal.tenant_id, body)
        return list_customers(principal)

    @app.post(
        "/inventory/imports",
        response_model=InventoryImportDraft,
        responses={400: {"model": ImportRejectedResponse}},
    )
    def create_inventory_import(  # pyright: ignore[reportUnusedFunction]
        principal: Admin, file: UploadFile
    ) -> InventoryImportDraft | JSONResponse:
        # 上限を超えて読まない（超過は too_large で読み取りが落とす）
        data = file.file.read(IMPORT_MAX_BYTES + 1)
        try:
            return inventory_imports.create_draft(
                _engine(),
                deps.blobs,
                tenant_id=principal.tenant_id,
                uid=principal.uid,
                data=data,
                file_name=file.filename or "",
                now=deps.clock.now(),
            )
        except ParseRejected as e:
            return JSONResponse(status_code=400, content={"code": e.code})

    @app.get("/inventory/imports", response_model=list[InventoryImportDraft])
    def list_inventory_imports(principal: Admin) -> list[InventoryImportDraft]:  # pyright: ignore[reportUnusedFunction]
        with tenant_session(_engine(), principal.tenant_id) as session:
            return inventory_imports.list_drafts(session)

    @app.get("/inventory/imports/{import_id}", response_model=InventoryImportDraft)
    def get_inventory_import(principal: Admin, import_id: UUID) -> InventoryImportDraft:  # pyright: ignore[reportUnusedFunction]
        try:
            with tenant_session(_engine(), principal.tenant_id) as session:
                return inventory_imports.get_draft(session, import_id)
        except inventory_imports.ImportNotFound:
            raise HTTPException(status_code=404, detail="not found") from None

    @app.post(
        "/inventory/imports/{import_id}/discard",
        response_model=InventoryImportDraft,
        responses=_CONFLICT,
    )
    def discard_inventory_import(  # pyright: ignore[reportUnusedFunction]
        principal: Admin, import_id: UUID, body: DiscardImportRequest
    ) -> InventoryImportDraft | JSONResponse:
        try:
            with tenant_session(_engine(), principal.tenant_id) as session:
                return inventory_imports.discard(session, import_id, body.version)
        except inventory_imports.ImportNotFound:
            raise HTTPException(status_code=404, detail="not found") from None
        except inventory_imports.ImportConflict as e:
            body_out = ConflictResponse(code=e.code, current_version=e.current_version)
            return JSONResponse(status_code=409, content=body_out.model_dump())

    @app.post(
        "/inventory/imports/{import_id}/apply",
        response_model=InventoryImportDraft,
        responses={**_CONFLICT, **_ROW_ERRORS},
    )
    def apply_inventory_import(  # pyright: ignore[reportUnusedFunction]
        principal: Admin, import_id: UUID, body: ApplyImportRequest
    ) -> InventoryImportDraft | JSONResponse:
        try:
            with tenant_session(_engine(), principal.tenant_id) as session:
                return inventory_imports.apply(
                    session,
                    principal.tenant_id,
                    import_id,
                    body,
                    uid=principal.uid,
                    now=deps.clock.now(),
                )
        except inventory_imports.ImportNotFound:
            raise HTTPException(status_code=404, detail="not found") from None
        except inventory_imports.ImportConflict as e:
            body_out = ConflictResponse(code=e.code, current_version=e.current_version)
            return JSONResponse(status_code=409, content=body_out.model_dump())

    @app.get("/settings", response_model=TenantSettings)
    def get_settings(principal: Viewer) -> TenantSettings:  # pyright: ignore[reportUnusedFunction]
        with tenant_session(_engine(), principal.tenant_id) as session:
            return load_settings(session, principal.tenant_id)

    @app.put("/settings", response_model=TenantSettings)
    def put_settings(principal: Admin, body: TenantSettings) -> TenantSettings:  # pyright: ignore[reportUnusedFunction]
        try:
            with tenant_session(_engine(), principal.tenant_id) as session:
                return save_settings(session, principal.tenant_id, body)
        except InvalidSettings:
            raise HTTPException(status_code=422, detail="invalid settings") from None

    @app.get("/users", response_model=list[UserOut])
    def list_users(principal: Viewer) -> list[UserOut]:  # pyright: ignore[reportUnusedFunction]
        rank = case((User.role == "admin", 0), (User.role == "approver", 1), else_=2)
        with tenant_session(_engine(), principal.tenant_id) as session:
            rows = session.scalars(select(User).order_by(rank, User.email)).all()
            return [
                UserOut(
                    uid=u.id,
                    email=u.email,
                    role=parse_role(u.role) or "viewer",
                    display_name=u.display_name,
                    active=u.active,
                )
                for u in rows
            ]

    @app.post(
        "/users/invite",
        response_model=UserOut,
        status_code=201,
        responses={409: {"model": ErrorOut}, 502: {"model": ErrorOut}},
    )
    def invite_user(principal: Admin, body: InviteRequest) -> UserOut | JSONResponse:  # pyright: ignore[reportUnusedFunction]
        try:
            with tenant_session(_engine(), principal.tenant_id) as session:
                return users_service.invite_user(
                    session,
                    deps.identity,
                    deps.summaries,
                    tenant_id=principal.tenant_id,
                    email=body.email,
                    role=body.role,
                    display_name=body.display_name,
                )
        except (
            users_service.UserConflict,
            users_service.LastAdminError,
            users_service.ExternalServiceError,
        ) as e:
            return _conflict_or_upstream(e)

    @app.post(
        "/users/{uid}/deactivate",
        response_model=UserOut,
        responses={409: {"model": ErrorOut}, 502: {"model": ErrorOut}},
    )
    def deactivate_user(principal: Admin, uid: str) -> UserOut | JSONResponse:  # pyright: ignore[reportUnusedFunction]
        try:
            return users_service.deactivate_user(
                _engine(), deps.identity, deps.summaries, tenant_id=principal.tenant_id, uid=uid
            )
        except users_service.UserNotFound:
            raise HTTPException(status_code=404, detail="not found") from None
        except (users_service.LastAdminError, users_service.ExternalServiceError) as e:
            return _conflict_or_upstream(e)

    return app
