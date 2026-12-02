import type { OrderSummary } from '../data/data-source';

export interface ReviewQueue {
  /** 確認待ち (needs_review と awaiting_approval) の注文。待ち時間の長い順 */
  readonly orders: readonly OrderSummary[];
  readonly count: number;
  /** いちばん古い updatedAt からの経過秒数。確認待ちがなければ null */
  readonly longestWaitSeconds: number | null;
}

export function isAwaitingReview(summary: OrderSummary): boolean {
  return summary.status === 'needs_review' || summary.status === 'awaiting_approval';
}

/** 待ち時間 (updatedAt からの経過秒数)。 */
export function waitSeconds(summary: OrderSummary, now: Temporal.Instant): number {
  return Math.max(
    0,
    Math.floor(now.since(Temporal.Instant.from(summary.updatedAt)).total('seconds')),
  );
}

export function reviewQueue(
  summaries: readonly OrderSummary[],
  now: Temporal.Instant,
): ReviewQueue {
  const orders = summaries
    .filter(isAwaitingReview)
    .sort(
      (a, b) => Temporal.Instant.compare(a.updatedAt, b.updatedAt) || a.receiptNo - b.receiptNo,
    );
  const oldest = orders[0];
  return {
    orders,
    count: orders.length,
    longestWaitSeconds: oldest ? waitSeconds(oldest, now) : null,
  };
}
