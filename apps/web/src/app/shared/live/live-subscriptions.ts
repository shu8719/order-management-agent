import type { ActivityDoc, OrderSummaryDoc, StatsDoc } from '../contract/firestore';
import type { Activity, OrderSummary, Stats, Unsubscribe } from '../data/data-source';
import type { DocSnapshot, FirestoreReader } from './firestore-reader';

// Firestore の購読 (設計書 8.2)。文書の形は contract/ の firestore.schema.json から生成した型。

const timeZone = 'Asia/Tokyo';

/** 進行中の注文の status (係の状態と、確認待ちの計算に使う) */
const activeStatuses: readonly OrderSummary['status'][] = [
  'queued',
  'processing',
  'needs_review',
  'awaiting_approval',
];

const activityLimit = 30;

function startOfToday(now: Temporal.Instant): string {
  return now.toZonedDateTimeISO(timeZone).startOfDay().toInstant().toString();
}

function toSummary(doc: DocSnapshot): OrderSummary {
  return { ...(doc.data as unknown as OrderSummaryDoc), id: doc.id };
}

// 同じ注文が 2 つのクエリにあり食い違うときは、版番号 (同じなら更新時刻) の新しい方を採る
function newer(a: OrderSummary, b: OrderSummary): OrderSummary {
  if (a.version !== b.version) return a.version > b.version ? a : b;
  return a.updatedAt >= b.updatedAt ? a : b;
}

function merge(
  first: ReadonlyMap<string, OrderSummary>,
  second: ReadonlyMap<string, OrderSummary>,
): OrderSummary[] {
  const merged = new Map(first);
  for (const [id, summary] of second) {
    const other = merged.get(id);
    merged.set(id, other ? newer(other, summary) : summary);
  }
  return [...merged.values()].sort(newestFirst);
}

function newestFirst(a: OrderSummary, b: OrderSummary): number {
  return b.receivedAt.localeCompare(a.receivedAt) || b.receiptNo - a.receiptNo;
}

/**
 * 注文の要約。進行中の注文と、今日 (東京) 受信した注文の 2 つのクエリを合わせる
 * (Firestore の 1 つのクエリでは「または」を複合インデックスなしに書けないため)。
 * 1 件の変更は両方のクエリから届くので、合わせた中身が前と同じなら渡さない
 * (同じ値で渡し直すと、紙の配置が計画し直されて、移る途中の動きが止まる)。
 * 最初の 1 回は、2 つのクエリの最初のスナップショットがそろってから渡す
 * (片方だけの途中の姿を渡すと、画面が「もともとあったもの」の基準を取り違え、開いた直後に読み上げてしまう)。
 */
export function subscribeSummaries(
  reader: FirestoreReader,
  tenantId: string,
  now: () => Temporal.Instant,
  listener: (summaries: readonly OrderSummary[]) => void,
): Unsubscribe {
  const collection = `tenants/${tenantId}/orderSummaries`;
  const parts: [Map<string, OrderSummary>, Map<string, OrderSummary>] = [new Map(), new Map()];
  const ready = [false, false];
  let last = '';
  const emit = () => {
    if (!ready.every(Boolean)) return;
    const merged = merge(parts[0], parts[1]);
    const key = JSON.stringify(merged);
    if (key === last) return;
    last = key;
    listener(merged);
  };
  const watch = (index: 0 | 1, where: readonly [string, 'in' | '>=', unknown]) =>
    reader.watchQuery({ collection, where }, (docs) => {
      parts[index] = new Map(docs.map((doc) => [doc.id, toSummary(doc)]));
      ready[index] = true;
      emit();
    });
  const stops = [
    watch(0, ['status', 'in', activeStatuses]),
    watch(1, ['receivedAt', '>=', startOfToday(now())]),
  ];
  return () => stops.forEach((stop) => stop());
}

/** 本日の数字。文書が無いか、日付が今日 (東京) でなければ null (まだ集計が無い)。 */
export function subscribeStats(
  reader: FirestoreReader,
  tenantId: string,
  now: () => Temporal.Instant,
  listener: (stats: Stats | null) => void,
): Unsubscribe {
  return reader.watchDoc(`tenants/${tenantId}/stats/today`, (data) => {
    const stats = data as StatsDoc | null;
    const today = now().toZonedDateTimeISO(timeZone).toPlainDate().toString();
    listener(stats?.date === today ? stats : null);
  });
}

/** 活動ログを新しい順に。 */
export function subscribeActivity(
  reader: FirestoreReader,
  tenantId: string,
  listener: (activity: readonly Activity[]) => void,
): Unsubscribe {
  return reader.watchQuery(
    { collection: `tenants/${tenantId}/activity`, orderBy: ['at', 'desc'], limit: activityLimit },
    (docs) =>
      listener(docs.map((doc) => ({ ...(doc.data as unknown as ActivityDoc), id: doc.id }))),
  );
}
