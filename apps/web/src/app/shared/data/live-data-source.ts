import type { components } from '../contract/api';
import { orderPageSize, orderTabs, statusesOf, type OrderTab } from '../domain/order-tabs';
import type { UploadRejectCode } from '../domain/upload';
import { ApiError, detailOf, unwrap, type ApiClient, type FetchResult } from '../live/api-client';
import type { FirestoreReader } from '../live/firestore-reader';
import { subscribeActivity, subscribeStats, subscribeSummaries } from '../live/live-subscriptions';
import type { Session } from '../live/session';
import {
  LastAdminError,
  UploadRejectedError,
  VersionConflictError,
  type DataSource,
  type InventoryRow,
  type OrderListQuery,
  type OrderSummary,
} from './data-source';

// 本物版の入口。API は openapi-fetch (contract の生成型)、表示用の写しは Firestore の購読で読む。
// contract にまだ無い値 (候補の在庫数・入荷予定・利用者の一覧など) は空で返す。

interface LiveOptions {
  readonly session: Session;
  readonly api: ApiClient;
  readonly firestore: FirestoreReader;
  readonly now?: () => Temporal.Instant;
}

type ApiSummary = components['schemas']['OrderSummaryOut'];

function summaryFromApi(item: ApiSummary, version: number): OrderSummary {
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
    version,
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

// 注文一覧の問い合わせ。status は、タブに入る status をカンマでつなぐ
function orderQuery(query: OrderListQuery, tab: OrderTab) {
  const statuses = statusesOf(tab);
  return {
    ...(statuses && { status: statuses.join(',') }),
    ...textFilters(query),
    page: tab === query.tab ? query.page : 1,
  };
}

/** 版番号を付けた操作。版番号が今の値と違えば (409) VersionConflictError にする */
async function versioned<T>(request: Promise<FetchResult<T>>): Promise<T> {
  try {
    return unwrap(await request);
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) throw new VersionConflictError();
    throw error;
  }
}

function stockOf(item: components['schemas']['InventoryItemOut'] | undefined) {
  return item ? { onHand: item.on_hand, asOf: item.as_of } : { onHand: null, asOf: null };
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
    .map((product) => ({
      product,
      ...stockOf(byProduct.get(product.id)),
      // 仮引当数と入荷予定は、contract (GET /inventory) にまだ無い
      provisional: null,
      incoming: [],
    }));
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
  // 購読中の注文の要約 (確認画面の受信日時と、一覧の版番号に使う)
  let latest = new Map<string, OrderSummary>();

  async function listOrders(query: OrderListQuery) {
    // 一覧の応答にはタブごとの件数が無いので、タブごとに 1 ページ目を問い合わせて total を数える
    const pages = await Promise.all(
      orderTabs.map(async (tab) =>
        unwrap(await api.GET('/orders', { params: { query: orderQuery(query, tab) } })),
      ),
    );
    const current = pages[orderTabs.indexOf(query.tab)]!;
    return {
      items: current.items.map((item) => summaryFromApi(item, latest.get(item.id)?.version ?? 0)),
      total: current.total,
      page: current.page,
      pageSize: orderPageSize,
      counts: Object.fromEntries(orderTabs.map((tab, i) => [tab, pages[i]!.total])) as Record<
        OrderTab,
        number
      >,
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
    if (result.response.status === 409 && detailOf(result.error) === 'last_admin') {
      throw new LastAdminError();
    }
    return unwrap(result);
  }

  return {
    getCurrentUser: () => session,
    subscribeOrderSummaries: (listener) =>
      subscribeSummaries(firestore, session.tenantId, now, (summaries) => {
        latest = new Map(summaries.map((s) => [s.id, s]));
        listener(summaries);
      }),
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
    createExport: async () => unwrap(await api.POST('/exports')),
    downloadExport: async (id) =>
      unwrap(
        await api.GET('/exports/{export_id}.csv', {
          params: { path: { export_id: id } },
          parseAs: 'blob',
        }),
      ),
    getOrderReview: async (id) => ({
      detail: await getOrder(id),
      receivedAt: latest.get(id)?.receivedAt ?? null,
      headerConfidence: {},
      candidateExtras: {},
      incoming: {},
      failureReason: null,
    }),
    // 回答納期 (replyDates) は contract の LineEdit にまだ無いので送らない
    approveOrder: (id, input) =>
      versioned(
        api.POST('/orders/{order_id}/approve', {
          params: { path: { order_id: id } },
          body: {
            version: input.version,
            line_edits: [...input.lineEdits],
            ...(input.headerEdit && { header_edit: input.headerEdit }),
          },
        }),
      ),
    rejectOrder: (id, input) =>
      versioned(
        api.POST('/orders/{order_id}/reject', {
          params: { path: { order_id: id } },
          body: { reason: input.reason, version: input.version },
        }),
      ),
    retryOrder: async (id) =>
      unwrap(await api.POST('/orders/{order_id}/retry', { params: { path: { order_id: id } } })),
    listCustomers: async () => unwrap(await api.GET('/customers')),
    putCustomers: async (customers) =>
      unwrap(await api.PUT('/customers', { body: [...customers] })),
    listProducts: async () => unwrap(await api.GET('/products')),
    putProducts: async (products) => unwrap(await api.PUT('/products', { body: [...products] })),
    listInventory,
    createInventoryImport: async (file) =>
      unwrap(await api.POST('/inventory/imports', fileBody(file))),
    applyInventoryImport: async (id, request) =>
      unwrap(
        await api.POST('/inventory/imports/{import_id}/apply', {
          params: { path: { import_id: id } },
          body: request,
        }),
      ),
    getSettings: async () => unwrap(await api.GET('/settings')),
    putSettings: async (settings) => unwrap(await api.PUT('/settings', { body: settings })),
    // 利用者の一覧の API (GET /users) は contract にまだ無い
    listUsers: async () => [],
    inviteUser: async (input) => unwrap(await api.POST('/users/invite', { body: input })),
    deactivateUser,
  };
}
