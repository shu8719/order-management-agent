import type { OrderSummary } from '../data/data-source';

type Status = OrderSummary['status'];

/** 注文一覧の絞り込みのタブ。表記は すべて・処理中・確認待ち・確定・差し戻し・失敗 */
export const orderTabs = [
  'all',
  'processing',
  'review',
  'confirmed',
  'rejected',
  'failed',
] as const;

export type OrderTab = (typeof orderTabs)[number];

// 各タブに入る status (docs/prd.md 「注文一覧」の対応表が正本)。all はすべて
const tabStatuses: Record<Exclude<OrderTab, 'all'>, readonly Status[]> = {
  processing: ['queued', 'processing'],
  review: ['needs_review', 'awaiting_approval'],
  confirmed: ['confirmed'],
  rejected: ['rejected'],
  failed: ['failed'],
};

/** 注文一覧の 1 ページの件数 */
export const orderPageSize = 20;

/** タブに入る status。all は null (絞り込まない) */
export function statusesOf(tab: OrderTab): readonly Status[] | null {
  return tab === 'all' ? null : tabStatuses[tab];
}

export function isInTab(status: Status, tab: OrderTab): boolean {
  return tab === 'all' || tabStatuses[tab].includes(status);
}

export function isOrderTab(value: string | null): value is OrderTab {
  return orderTabs.some((tab) => tab === value);
}

/** タブごとの件数。 */
export function countByTab(
  summaries: readonly { readonly status: Status }[],
): Record<OrderTab, number> {
  return Object.fromEntries(
    orderTabs.map((tab) => [tab, summaries.filter((s) => isInTab(s.status, tab)).length]),
  ) as Record<OrderTab, number>;
}
