import { useSyncExternalStore } from 'react';
import type { DataSource, OrderSummary } from './data-source';
import { useDataSource } from './data-source-context';

interface SummaryStore {
  subscribe(onChange: () => void): () => void;
  getSnapshot(): readonly OrderSummary[];
}

const empty: readonly OrderSummary[] = [];
const stores = new WeakMap<DataSource, SummaryStore>();

// 入口の購読 (値を渡す形) を、useSyncExternalStore が読める形 (変化の通知と今の値) に包む。
// 入口ごとに 1 つだけ作り、画面のどこから読んでも購読は 1 本にする。
function createStore(dataSource: DataSource): SummaryStore {
  let snapshot = empty;
  const listeners = new Set<() => void>();
  let unsubscribeSource: (() => void) | null = null;
  return {
    subscribe(onChange) {
      listeners.add(onChange);
      unsubscribeSource ??= dataSource.subscribeOrderSummaries((summaries) => {
        snapshot = summaries;
        listeners.forEach((listener) => listener());
      });
      return () => {
        listeners.delete(onChange);
        if (listeners.size > 0) return;
        unsubscribeSource?.();
        unsubscribeSource = null;
      };
    },
    getSnapshot: () => snapshot,
  };
}

function storeFor(dataSource: DataSource): SummaryStore {
  let store = stores.get(dataSource);
  if (!store) {
    store = createStore(dataSource);
    stores.set(dataSource, store);
  }
  return store;
}

/** 注文の要約を購読し、変わるたびに再描画する。 */
export function useOrderSummaries(): readonly OrderSummary[] {
  const store = storeFor(useDataSource());
  return useSyncExternalStore(store.subscribe, store.getSnapshot);
}
