import type { Activity, CurrentUser, DataSource, OrderSummary, Role, Stats } from './data-source';

// 架空データ版の入口。単体テスト・E2E・手元の確認で使い、API や Firestore にはつながない。

const tenantName = 'サンプル精工株式会社';

const users: Record<Role, CurrentUser> = {
  admin: { uid: 'fixture-admin', displayName: '鈴木 一郎', role: 'admin', tenantName },
  approver: { uid: 'fixture-approver', displayName: '佐藤 花子', role: 'approver', tenantName },
  viewer: { uid: 'fixture-viewer', displayName: '高橋 健', role: 'viewer', tenantName },
};

export interface FixtureOptions {
  readonly role?: Role;
  readonly orderSummaries?: readonly OrderSummary[];
  readonly stats?: Stats | null;
  readonly activity?: readonly Activity[];
}

const defaults = {
  role: 'approver',
  orderSummaries: [],
  stats: null,
  activity: [],
} as const satisfies Required<FixtureOptions>;

// 今は値が変わらないので、登録したときに 1 回渡すだけにする (更新の模擬はステップ 2)
function subscribeOnce<T>(value: T) {
  return (listener: (value: T) => void) => {
    listener(value);
    return () => undefined;
  };
}

export function createFixtureDataSource(options: FixtureOptions = {}): DataSource {
  const { role, orderSummaries, stats, activity } = { ...defaults, ...options };
  return {
    getCurrentUser: () => users[role],
    subscribeOrderSummaries: subscribeOnce(orderSummaries),
    subscribeStats: subscribeOnce(stats),
    subscribeActivity: subscribeOnce(activity),
    uploadDocument: () => Promise.reject(new Error('アップロードはステップ 3 で作る')),
  };
}
