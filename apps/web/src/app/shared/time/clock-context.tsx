import { createContext, use, useSyncExternalStore, type ReactNode } from 'react';
import { systemClock, type Clock } from './clock';

interface ClockStore {
  subscribe(onChange: () => void): () => void;
  getSnapshot(): Temporal.Instant;
}

// useSyncExternalStore の getSnapshot は、合図の間は同じ値を返す必要があるので、読んだ時刻を覚えておく
function createClockStore(clock: Clock): ClockStore {
  let snapshot = clock.now();
  return {
    subscribe(onChange) {
      return clock.subscribe(() => {
        snapshot = clock.now();
        onChange();
      });
    },
    getSnapshot: () => snapshot,
  };
}

const ClockContext = createContext<ClockStore>(createClockStore(systemClock));
const stores = new WeakMap<Clock, ClockStore>();

function storeFor(clock: Clock): ClockStore {
  let store = stores.get(clock);
  if (!store) {
    store = createClockStore(clock);
    stores.set(clock, store);
  }
  return store;
}

export function ClockProvider({ clock, children }: { clock: Clock; children: ReactNode }) {
  return <ClockContext value={storeFor(clock)}>{children}</ClockContext>;
}

/** 今の時刻。時計の合図で再描画する。 */
// eslint-disable-next-line react-refresh/only-export-components -- Provider と対になる読み出しの hook
export function useNow(): Temporal.Instant {
  const store = use(ClockContext);
  return useSyncExternalStore(store.subscribe, store.getSnapshot);
}
