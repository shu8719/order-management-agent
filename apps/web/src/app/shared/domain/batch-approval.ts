import type { OrderSummary } from '../data/data-source';

/**
 * まとめて承認に選べるか。バックエンドが付ける batchApprovable (「問題なし」= awaiting_approval で、
 * 確認の理由が一度も付かず、人の修正も入っていない) だけで決める (docs/prd.md 「OrderSummary」)。
 */
export function batchSelectable(summary: Pick<OrderSummary, 'batchApprovable'>): boolean {
  return summary.batchApprovable;
}
