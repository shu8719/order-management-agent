import type { Unsubscribe } from '../data/data-source';

// Firestore の購読の入口 (本物版は Firebase の onSnapshot、テストは差し替え)。

export interface DocSnapshot {
  readonly id: string;
  readonly data: Record<string, unknown>;
}

export interface FirestoreQuery {
  /** コレクションのパス (例: tenants/{t}/orderSummaries) */
  readonly collection: string;
  readonly where?: readonly [field: string, op: 'in' | '>=', value: unknown];
  readonly orderBy?: readonly [field: string, direction: 'asc' | 'desc'];
  readonly limit?: number;
}

export interface FirestoreReader {
  /** クエリに合う文書を、変わるたびに渡す */
  watchQuery(query: FirestoreQuery, onDocs: (docs: readonly DocSnapshot[]) => void): Unsubscribe;
  /** 1 つの文書を、変わるたびに渡す。無ければ null */
  watchDoc(path: string, onDoc: (data: Record<string, unknown> | null) => void): Unsubscribe;
}
