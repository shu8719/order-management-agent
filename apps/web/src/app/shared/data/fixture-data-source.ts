import type {
  Activity,
  CurrentUser,
  DataSource,
  OrderSummary,
  Role,
  Stats,
  Unsubscribe,
} from './data-source';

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
  const { role, orderSummaries, stats, activity } = { ...defaults, ...options };
  const summariesValue = createValue(orderSummaries);
  const statsValue = createValue(stats);
  const activityValue = createValue(activity);
  return {
    getCurrentUser: () => users[role],
    subscribeOrderSummaries: summariesValue.subscribe,
    subscribeStats: statsValue.subscribe,
    subscribeActivity: activityValue.subscribe,
    uploadDocument: () => Promise.reject(new Error('アップロードはステップ 3 で作る')),
    setOrderSummaries: summariesValue.set,
    setStats: statsValue.set,
    addActivity: (entry) =>
      activityValue.set([entry, ...activityValue.get()].slice(0, activityLimit)),
    getOrderSummaries: summariesValue.get,
  };
}
