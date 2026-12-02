import type { Unsubscribe } from './data-source';

/** 入口の購読 (値を渡す形) を、useSyncExternalStore が読める形 (変化の通知と今の値) に包んだもの。 */
export interface SubscriptionStore<T> {
  subscribe(onChange: () => void): () => void;
  getSnapshot(): T;
}

/**
 * 入口の購読を 1 本だけ張り、画面のどこから読んでも同じ値を返すストアを作る。
 * 最初の読み手が来たときに購読を始め、最後の読み手が去ったらやめる。
 */
export function createSubscriptionStore<T>(
  subscribeSource: (listener: (value: T) => void) => Unsubscribe,
  initial: T,
): SubscriptionStore<T> {
  let snapshot = initial;
  const listeners = new Set<() => void>();
  let unsubscribeSource: Unsubscribe | null = null;
  return {
    subscribe(onChange) {
      listeners.add(onChange);
      unsubscribeSource ??= subscribeSource((value) => {
        snapshot = value;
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
