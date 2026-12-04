import type { components } from '../contract/api';
import { statusesOf } from '../domain/order-tabs';
import type { UploadRejectCode } from '../domain/upload';
import { ApiError, unwrap, type ApiClient, type FetchResult } from '../live/api-client';
import type { FirestoreReader } from '../live/firestore-reader';
import { subscribeActivity, subscribeStats, subscribeSummaries } from '../live/live-subscriptions';
import type { Session } from '../live/session';
import { incomingOf } from '../domain/review-detail';
import { tokyoDateOf } from '../time/tokyo-time';
import {
  InvalidEditError,
  InvalidRowsError,
  InviteError,
  LastAdminError,
  NothingToExportError,
  OrderStateError,
  ImportConflictError,
  ImportRejectedError,
  type ImportRejectCode,
  UploadRejectedError,
  VersionConflictError,
  type DataSource,
  type HeaderField,
  type InventoryRow,
  type OrderDetail,
  type OrderListQuery,
  type OrderReview,
  type OrderSummary,
  type RowFieldError,
} from './data-source';

// 本物版の入口。API は openapi-fetch (contract の生成型)、表示用の写しは Firestore の購読で読む。
// contract にまだ無い値 (取引先と受信日時の確信度) は空で返す。
// 役割が足りず断られた (403) ときは、authorized-fetch が ForbiddenError を投げる。

interface LiveOptions {
  readonly session: Session;
  readonly api: ApiClient;
  readonly firestore: FirestoreReader;
  readonly now?: () => Temporal.Instant;
}

type ApiSummary = components['schemas']['OrderSummaryOut'];

function summaryFromApi(item: ApiSummary): OrderSummary {
  return {
    id: item.id,
    receiptNo: item.receipt_no,
    customerName: item.customer_name,
    receivedAt: item.received_at,
    source: item.source,
    lineCount: item.line_count,
    amount: item.amount,
    stage: item.stage,
    status: item.status,
    progressText: item.progress_text,
    reviewReason: item.review_reason,
    updatedAt: item.updated_at,
    batchApprovable: item.batch_approvable,
    version: item.version,
  };
}

// 検索と期間 (空の値は送らない)
function textFilters(query: OrderListQuery) {
  return {
    ...(query.q && { q: query.q }),
    ...(query.from && { date_from: query.from }),
    ...(query.to && { date_to: query.to }),
  };
}

// 注文一覧の問い合わせ。status は、タブに入る status をカンマでつなぐ (「すべて」は送らない)
function orderQuery(query: OrderListQuery) {
  const statuses = statusesOf(query.tab);
  return {
    ...(statuses && { status: statuses.join(',') }),
    ...textFilters(query),
    page: query.page,
  };
}

/** 断られた応答の code (ConflictResponse・ErrorOut) */
function errorCodeOf(body: unknown): string | null {
  if (typeof body !== 'object' || body === null || !('code' in body)) return null;
  return typeof body.code === 'string' ? body.code : null;
}

/** 断られた応答を、画面が扱う失敗に置き換える (置き換えないなら ApiError のまま) */
type ErrorMapping = (error: ApiError) => Error;

/** API を呼び、断られたら mapping で画面が扱う失敗にする */
async function call<T>(request: Promise<FetchResult<T>>, mapping: ErrorMapping): Promise<T> {
  try {
    return unwrap(await request);
  } catch (error) {
    throw error instanceof ApiError ? mapping(error) : error;
  }
}

/**
 * 注文の操作 (承認・差し戻し・再実行) の 409。ConflictResponse.code が version_conflict のときだけ
 * VersionConflictError、invalid_state は OrderStateError
 */
function orderActionError(error: ApiError): Error {
  const code = error.status === 409 ? errorCodeOf(error.body) : null;
  if (code === 'version_conflict') return new VersionConflictError();
  if (code === 'invalid_state') return new OrderStateError();
  return error;
}

/** 承認。修正を受け付けない (422) ときは InvalidEditError (修正を送るのは承認だけ) */
function approveError(error: ApiError): Error {
  return error.status === 422 ? new InvalidEditError() : orderActionError(error);
}

function exportError(error: ApiError): Error {
  const nothing = error.status === 409 && errorCodeOf(error.body) === 'nothing_to_export';
  return nothing ? new NothingToExportError() : error;
}

function propertyOf(value: unknown, key: string): unknown {
  return typeof value === 'object' && value !== null
    ? (value as Record<string, unknown>)[key]
    : undefined;
}

/** 422 RowErrorsOut の 1 件 ({loc: ["body", 行の位置, 項目名], msg, type})。msg は画面に出さない */
function rowFieldErrorOf(item: unknown): RowFieldError {
  const loc = propertyOf(item, 'loc');
  const type = propertyOf(item, 'type');
  const [, index, field] = Array.isArray(loc) ? loc : [];
  return {
    index: typeof index === 'number' ? index : null,
    field: typeof field === 'string' ? field : null,
    type: typeof type === 'string' ? type : '',
  };
}

/** マスタ・在庫数の登録の 422 は、行の誤り (InvalidRowsError) */
function rowsError(error: ApiError): Error {
  if (error.status !== 422) return error;
  const body = error.body as { detail?: unknown } | null;
  const detail = Array.isArray(body?.detail) ? body.detail : [];
  return new InvalidRowsError(detail.map(rowFieldErrorOf));
}

const importRejectCodes: ReadonlySet<string> = new Set<ImportRejectCode>([
  'unsupported_type',
  'too_large',
  'too_many_rows',
  'no_header',
  'empty',
]);

/** 在庫表のファイルを断る 400 は ImportRejectedError (code は ImportRejectedResponse.code) */
function importRejectedError(error: ApiError): Error {
  const code = error.status === 400 ? errorCodeOf(error.body) : null;
  // 知らない理由は ApiError のまま (画面は汎用の文にする)
  return code !== null && importRejectCodes.has(code)
    ? new ImportRejectedError(code as ImportRejectCode)
    : error;
}

/** 取り込みの下書きへの操作の 409 (version_conflict・invalid_state) は ImportConflictError */
function importConflictError(error: ApiError): Error {
  const code = error.status === 409 ? errorCodeOf(error.body) : null;
  return code === 'version_conflict' || code === 'invalid_state'
    ? new ImportConflictError(code)
    : error;
}

/**
 * 反映の 422 は、行の誤り (InvalidRowsError)。loc は ["body", "rows", 行の位置, 項目名] のことも
 * ["body", 行の位置, 項目名] のこともあるので、最初の数を行の位置、最後の文字を項目名として読む
 */
function applyError(error: ApiError): Error {
  if (error.status !== 422) return importConflictError(error);
  const body = error.body as { detail?: unknown } | null;
  const detail = Array.isArray(body?.detail) ? body.detail : [];
  return new InvalidRowsError(
    detail.map((item): RowFieldError => {
      const loc = propertyOf(item, 'loc');
      const parts = Array.isArray(loc) ? loc.slice(1) : [];
      const index = parts.find((part) => typeof part === 'number');
      const field = parts.filter((part) => typeof part === 'string' && part !== 'rows').at(-1);
      const type = propertyOf(item, 'type');
      return {
        index: typeof index === 'number' ? index : null,
        field: typeof field === 'string' ? field : null,
        type: typeof type === 'string' ? type : '',
      };
    }),
  );
}

function inviteError(error: ApiError): Error {
  const code = errorCodeOf(error.body);
  return code === 'conflict' || code === 'upstream_failure' ? new InviteError(code) : error;
}

// API の確信度の名前 (読取係が付ける注文番号と希望納期) を、確認画面の項目の名前にする
const headerConfidenceFields: Readonly<Record<string, HeaderField>> = {
  order_number: 'orderNumber',
  requested_date: 'requestedDate',
};

function headerConfidenceOf(detail: OrderDetail): OrderReview['headerConfidence'] {
  return Object.fromEntries(
    Object.entries(detail.header_confidence).flatMap(([name, value]) => {
      const field = headerConfidenceFields[name];
      return field ? [[field, value]] : [];
    }),
  );
}

/** 注文の詳細から、確認画面の内容を作る */
export function orderReviewOf(detail: OrderDetail): OrderReview {
  return {
    detail,
    receivedAt: detail.received_at,
    headerConfidence: headerConfidenceOf(detail),
    incoming: incomingOf(detail),
    failureReason: detail.failure_reason,
  };
}

// 在庫の行が無い品目は、在庫数・時点・仮引当数を null にする。時点は東京の日付にする
function stockOf(item: components['schemas']['InventoryItemOut'] | undefined) {
  if (!item) return { onHand: null, asOf: null, provisional: null, incoming: [] };
  return {
    onHand: item.on_hand,
    asOf: tokyoDateOf(item.as_of),
    provisional: item.provisional,
    incoming: item.incoming,
  };
}

function inventoryRows(
  products: readonly components['schemas']['ProductOut'][],
  inventory: readonly components['schemas']['InventoryItemOut'][],
  q: string,
): InventoryRow[] {
  const byProduct = new Map(inventory.map((item) => [item.product_id, item]));
  const text = q.trim();
  return products
    .filter((p) => text === '' || p.code.includes(text) || p.name.includes(text))
    .map((product) => ({ product, ...stockOf(byProduct.get(product.id)) }));
}

/** ファイルを multipart/form-data の file として送る */
function fileBody(file: File) {
  return {
    body: { file: file.name },
    bodySerializer: () => {
      const form = new FormData();
      form.append('file', file, file.name);
      return form;
    },
  };
}

export function createLiveDataSource({
  session,
  api,
  firestore,
  now = () => Temporal.Now.instant(),
}: LiveOptions): DataSource {
  // 一覧は 1 回の問い合わせで、タブごとの件数 (counts)・1 ページの件数・版番号も応答から読む
  async function listOrders(query: OrderListQuery) {
    const page = unwrap(await api.GET('/orders', { params: { query: orderQuery(query) } }));
    return {
      items: page.items.map(summaryFromApi),
      total: page.total,
      page: page.page,
      pageSize: page.page_size,
      counts: page.counts,
    };
  }

  async function uploadDocument(file: File) {
    const result = await api.POST('/documents', fileBody(file));
    if (result.response.status === 400) {
      throw new UploadRejectedError((result.error as { code: UploadRejectCode }).code);
    }
    return unwrap(result);
  }

  async function getOrder(id: string) {
    return unwrap(await api.GET('/orders/{order_id}', { params: { path: { order_id: id } } }));
  }

  async function listInventory(q: string) {
    const [products, inventory] = await Promise.all([
      api.GET('/products').then(unwrap),
      api.GET('/inventory').then(unwrap),
    ]);
    return inventoryRows(products, inventory, q);
  }

  async function deactivateUser(uid: string) {
    const result = await api.POST('/users/{uid}/deactivate', { params: { path: { uid } } });
    if (result.response.status === 409 && errorCodeOf(result.error) === 'last_admin') {
      throw new LastAdminError();
    }
    return unwrap(result);
  }

  return {
    getCurrentUser: () => session,
    subscribeOrderSummaries: (listener) =>
      subscribeSummaries(firestore, session.tenantId, now, listener),
    subscribeStats: (listener) => subscribeStats(firestore, session.tenantId, now, listener),
    subscribeActivity: (listener) => subscribeActivity(firestore, session.tenantId, listener),
    uploadDocument,
    listOrders,
    getOrder,
    approveBatch: async (items) =>
      unwrap(
        await api.POST('/orders/approve-batch', {
          body: { items: items.map((i) => ({ order_id: i.orderId, version: i.version })) },
        }),
      ),
    getExportStatus: async () => {
      const status = unwrap(await api.GET('/exports'));
      return { pending: status.pending_count, exports: status.items };
    },
    createExport: () => call(api.POST('/exports'), exportError),
    downloadExport: async (id) =>
      unwrap(
        await api.GET('/exports/{export_id}.csv', {
          params: { path: { export_id: id } },
          parseAs: 'blob',
        }),
      ),
    getOrderReview: async (id) => orderReviewOf(await getOrder(id)),
    approveOrder: (id, input) =>
      call(
        api.POST('/orders/{order_id}/approve', {
          params: { path: { order_id: id } },
          body: {
            version: input.version,
            line_edits: [...input.lineEdits],
            ...(input.headerEdit && { header_edit: input.headerEdit }),
          },
        }),
        approveError,
      ),
    rejectOrder: (id, input) =>
      call(
        api.POST('/orders/{order_id}/reject', {
          params: { path: { order_id: id } },
          body: { reason: input.reason, version: input.version },
        }),
        orderActionError,
      ),
    retryOrder: (id) =>
      call(
        api.POST('/orders/{order_id}/retry', { params: { path: { order_id: id } } }),
        orderActionError,
      ),
    listCustomers: async () => unwrap(await api.GET('/customers')),
    putCustomers: (customers) => call(api.PUT('/customers', { body: [...customers] }), rowsError),
    listProducts: async () => unwrap(await api.GET('/products')),
    putProducts: (products) => call(api.PUT('/products', { body: [...products] }), rowsError),
    listInventory,
    putInventory: async (edits) => {
      await call(api.PUT('/inventory', { body: [...edits] }), rowsError);
    },
    createInventoryImport: (file) =>
      call(api.POST('/inventory/imports', fileBody(file)), importRejectedError),
    applyInventoryImport: (id, request) =>
      call(
        api.POST('/inventory/imports/{import_id}/apply', {
          params: { path: { import_id: id } },
          body: request,
        }),
        applyError,
      ),
    discardInventoryImport: (id, version) =>
      call(
        api.POST('/inventory/imports/{import_id}/discard', {
          params: { path: { import_id: id } },
          body: { version },
        }),
        importConflictError,
      ),
    getSettings: async () => unwrap(await api.GET('/settings')),
    putSettings: async (settings) => unwrap(await api.PUT('/settings', { body: settings })),
    listUsers: async () => unwrap(await api.GET('/users')),
    inviteUser: (input) => call(api.POST('/users/invite', { body: input }), inviteError),
    deactivateUser,
  };
}
