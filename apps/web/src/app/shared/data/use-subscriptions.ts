import { useSyncExternalStore } from 'react';
import type { Activity, DataSource, OrderSummary, Stats } from './data-source';
import { useDataSource } from './data-source-context';
import { createSubscriptionStore, type SubscriptionStore } from './subscription-store';

interface Stores {
  readonly orderSummaries: SubscriptionStore<readonly OrderSummary[]>;
  readonly stats: SubscriptionStore<Stats | null>;
  readonly activity: SubscriptionStore<readonly Activity[]>;
}

const noSummaries: readonly OrderSummary[] = [];
const noActivity: readonly Activity[] = [];
const cache = new WeakMap<DataSource, Stores>();

// 入口ごとに 1 組だけ作り、画面のどこから読んでも購読は種類ごとに 1 本にする
function storesFor(dataSource: DataSource): Stores {
  let stores = cache.get(dataSource);
  if (!stores) {
    stores = {
      orderSummaries: createSubscriptionStore(
        (listener) => dataSource.subscribeOrderSummaries(listener),
        noSummaries,
      ),
      stats: createSubscriptionStore<Stats | null>(
        (listener) => dataSource.subscribeStats(listener),
        null,
      ),
      activity: createSubscriptionStore(
        (listener) => dataSource.subscribeActivity(listener),
        noActivity,
      ),
    };
    cache.set(dataSource, stores);
  }
  return stores;
}

function useStore<T>(pick: (stores: Stores) => SubscriptionStore<T>): T {
  const store = pick(storesFor(useDataSource()));
  return useSyncExternalStore(store.subscribe, store.getSnapshot);
}

/** 注文の要約を購読し、変わるたびに再描画する。 */
export function useOrderSummaries(): readonly OrderSummary[] {
  return useStore((stores) => stores.orderSummaries);
}

/** 本日の数字を購読する。まだ集計が無いときは null。 */
export function useStats(): Stats | null {
  return useStore((stores) => stores.stats);
}

/** 活動ログを新しい順に購読する。 */
export function useActivity(): readonly Activity[] {
  return useStore((stores) => stores.activity);
}
