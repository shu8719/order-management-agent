import type {
  Activity,
  CurrentUser,
  DataSource,
  DocumentUploadResponse,
  OrderSummary,
  Role,
  Stats,
  Unsubscribe,
} from './data-source';
import {
  approveBatch,
  exportCsv,
  newExport,
  upload,
  type OperationResult,
} from './fixture-operations';
import { fixtureDetail, queryOrders } from './fixture-orders';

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
    getOrder: async (id) => fixtureDetail(findOrder(id)),
    approveBatch: async (items) => apply(approveBatch(summariesValue.get(), items, now())),
    getExportStatus: async () => exports.status(summariesValue.get()),
    createExport: async () => exports.create(summariesValue.get(), now()),
    downloadExport: async (id) => exports.download(id),
  };
}

// CSV 出力。出力した注文を覚えておき、まだ出力していない確定の注文だけを次に出力する
function createExports() {
  const exported = new Set<string>();
  const records: ReturnType<typeof newExport>[] = [];
  const files = new Map<string, string>();
  const pendingOf = (summaries: readonly OrderSummary[]) =>
    summaries.filter((s) => s.status === 'confirmed' && !exported.has(s.id));
  return {
    status: (summaries: readonly OrderSummary[]) => ({
      pending: pendingOf(summaries).length,
      exports: [...records],
    }),
    create(summaries: readonly OrderSummary[], at: Temporal.Instant) {
      const orders = pendingOf(summaries);
      const record = newExport(orders.length, at, records.length + 1);
      orders.forEach((o) => exported.add(o.id));
      records.unshift(record);
      files.set(record.id, exportCsv(orders));
      return record;
    },
    download(id: string) {
      const csv = files.get(id);
      if (csv === undefined) throw new Error(`出力 ${id} が無い`);
      return new Blob([csv], { type: 'text/csv' });
    },
  };
}
