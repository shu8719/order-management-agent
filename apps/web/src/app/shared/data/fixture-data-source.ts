import type {
  Activity,
  CurrentUser,
  DataSource,
  DocumentUploadResponse,
  OrderDetail,
  OrderSummary,
  Role,
  Stats,
  Unsubscribe,
} from './data-source';
import { NothingToExportError } from './data-source';
import {
  approveBatch,
  exportCsv,
  newExport,
  upload,
  type OperationResult,
} from './fixture-operations';
import { createMasterStore } from './fixture-master-store';
import { fixtureDetail, fixtureReview, queryOrders } from './fixture-orders';
import {
  approveOrder,
  rejectOrder,
  retryOrder,
  type ReviewOperationResult,
} from './fixture-review-operations';

// 架空データ版の入口。単体テスト・E2E・手元の確認で使い、API や Firestore にはつながない。
// 値を差し替える関数 (set* / addActivity) を持ち、テストと更新の模擬 (fixture-simulation.ts) が使う。

const tenantName = 'サンプル精工株式会社';

const users: Record<Role, CurrentUser> = {
  admin: { uid: 'fixture-admin', displayName: '鈴木 一郎', role: 'admin', tenantName },
  approver: { uid: 'fixture-approver', displayName: '佐藤 花子', role: 'approver', tenantName },
  viewer: { uid: 'fixture-viewer', displayName: '高橋 健', role: 'viewer', tenantName },
};

/** 活動ログに残す件数 */
const activityLimit = 30;

export interface FixtureOptions {
  readonly role?: Role;
  readonly orderSummaries?: readonly OrderSummary[];
  readonly stats?: Stats | null;
  /** 新しい順 */
  readonly activity?: readonly Activity[];
  /** 操作 (承認・出力・アップロード) の時刻。既定は本物の今の時刻 */
  readonly now?: () => Temporal.Instant;
}

export interface FixtureDataSource extends DataSource {
  setOrderSummaries(summaries: readonly OrderSummary[]): void;
  setStats(stats: Stats | null): void;
  /** 活動ログの先頭 (いちばん新しい位置) に足す */
  addActivity(entry: Activity): void;
  getOrderSummaries(): readonly OrderSummary[];
}

const defaults = {
  role: 'approver',
  orderSummaries: [],
  stats: null,
  activity: [],
  now: () => Temporal.Now.instant(),
} as const satisfies Required<FixtureOptions>;

/** 値を持ち、購読者に今の値をすぐ 1 回渡し、差し替えるたびに渡す入れ物。 */
function createValue<T>(initial: T) {
  let value = initial;
  const listeners = new Set<(value: T) => void>();
  return {
    get: () => value,
    set(next: T) {
      value = next;
      listeners.forEach((listener) => listener(value));
    },
    subscribe(listener: (value: T) => void): Unsubscribe {
      listeners.add(listener);
      listener(value);
      return () => listeners.delete(listener);
    },
  };
}

export function createFixtureDataSource(options: FixtureOptions = {}): FixtureDataSource {
  const { role, orderSummaries, stats, activity, now } = { ...defaults, ...options };
  const summariesValue = createValue(orderSummaries);
  const statsValue = createValue(stats);
  const activityValue = createValue(activity);
  const exports = createExports();
  const received = new Map<string, DocumentUploadResponse>();

  const addActivity = (entry: Activity) =>
    activityValue.set([entry, ...activityValue.get()].slice(0, activityLimit));

  // 操作の結果 (注文の要約と活動ログ) を反映し、購読者に知らせる
  function apply<T>(result: OperationResult<T>): T {
    summariesValue.set(result.summaries);
    result.activity.forEach(addActivity);
    return result.value;
  }

  function findOrder(id: string): OrderSummary {
    const summary = summariesValue.get().find((s) => s.id === id);
    if (!summary) throw new Error(`注文 ${id} が無い`);
    return summary;
  }

  // 確認画面で直した注文の詳細を覚えておく。状態・段階・版番号は、いつも注文の要約に合わせる
  const details = new Map<string, OrderDetail>();
  function detailOf(summary: OrderSummary): OrderDetail {
    const stored = details.get(summary.id) ?? fixtureDetail(summary);
    return { ...stored, stage: summary.stage, status: summary.status, version: summary.version };
  }

  function applyReview<T>(result: ReviewOperationResult<T>): T {
    details.set(result.detail.id, result.detail);
    return apply(result);
  }

  const master = createMasterStore({
    now,
    exportedLines: (ids) =>
      ids.flatMap((exportId) =>
        exports.orderIds(exportId).flatMap((orderId) => {
          const summary = summariesValue.get().find((s) => s.id === orderId);
          return summary ? detailOf(summary).lines : [];
        }),
      ),
    markReflected: (ids, importId) => exports.markReflected(ids, importId),
  });

  // 承認で品番と取引先を引くときは、今の品番マスタと取引先を使う
  async function catalog() {
    return { products: await master.listProducts(), customers: await master.listCustomers() };
  }

  return {
    getCurrentUser: () => users[role],
    subscribeOrderSummaries: summariesValue.subscribe,
    subscribeStats: statsValue.subscribe,
    subscribeActivity: activityValue.subscribe,
    setOrderSummaries: summariesValue.set,
    setStats: statsValue.set,
    addActivity,
    getOrderSummaries: summariesValue.get,
    uploadDocument: async (file) => {
      const value = apply(upload(summariesValue.get(), received, file, now()));
      if (!value.duplicate) received.set(`${file.name}:${file.size}`, value);
      return value;
    },
    listOrders: async (query) => queryOrders(summariesValue.get(), query),
    getOrder: async (id) => detailOf(findOrder(id)),
    getOrderReview: async (id) => {
      const summary = findOrder(id);
      return fixtureReview(summary, detailOf(summary));
    },
    approveOrder: async (id, input) => {
      const summary = findOrder(id);
      return applyReview(
        approveOrder(
          summariesValue.get(),
          summary,
          detailOf(summary),
          input,
          await catalog(),
          now(),
        ),
      );
    },
    rejectOrder: async (id, input) => {
      const summary = findOrder(id);
      return applyReview(
        rejectOrder(summariesValue.get(), summary, detailOf(summary), input, now()),
      );
    },
    retryOrder: async (id) => {
      const summary = findOrder(id);
      return applyReview(retryOrder(summariesValue.get(), summary, detailOf(summary), now()));
    },
    ...master,
    approveBatch: async (items) => apply(approveBatch(summariesValue.get(), items, now())),
    getExportStatus: async () => exports.status(summariesValue.get()),
    createExport: async () => exports.create(summariesValue.get(), now()),
    downloadExport: async (id) => exports.download(id),
  };
}

// CSV 出力。出力した注文を覚えておき、まだ出力していない確定の注文だけを次に出力する
function createExports() {
  const exported = new Set<string>();
  let records: ReturnType<typeof newExport>[] = [];
  const files = new Map<string, string>();
  const ordersOf = new Map<string, readonly string[]>();
  const pendingOf = (summaries: readonly OrderSummary[]) =>
    summaries.filter((s) => s.status === 'confirmed' && !exported.has(s.id));
  return {
    status: (summaries: readonly OrderSummary[]) => ({
      pending: pendingOf(summaries).length,
      exports: [...records],
    }),
    create(summaries: readonly OrderSummary[], at: Temporal.Instant) {
      const orders = pendingOf(summaries);
      // 本物版と同じく、出すものが無ければ断る (409 nothing_to_export)
      if (orders.length === 0) throw new NothingToExportError();
      const record = newExport(orders.length, at, records.length + 1);
      orders.forEach((o) => exported.add(o.id));
      records = [record, ...records];
      files.set(record.id, exportCsv(orders));
      ordersOf.set(
        record.id,
        orders.map((o) => o.id),
      );
      return record;
    },
    /** その出力に入っていた注文の ID */
    orderIds: (id: string) => ordersOf.get(id) ?? [],
    /** 在庫の取り込みで「この在庫表に反映済み」と選ばれた出力に印を付ける */
    markReflected(ids: readonly string[], importId: string) {
      records = records.map((r) =>
        ids.includes(r.id) ? { ...r, reflected_in_import_id: importId } : r,
      );
    },
    download(id: string) {
      const csv = files.get(id);
      if (csv === undefined) throw new Error(`出力 ${id} が無い`);
      return new Blob([csv], { type: 'text/csv' });
    },
  };
}
