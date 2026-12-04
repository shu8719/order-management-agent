import type { OrderSummary } from '../shared/data/data-source';
import { agentLabels } from '../shared/ui/agent-labels';

function newOrderText(order: OrderSummary): string {
  if (order.status === 'awaiting_approval') return `#${order.receiptNo} が最終承認待ちになりました`;
  const agent =
    order.stage in agentLabels ? agentLabels[order.stage as keyof typeof agentLabels] : null;
  return agent
    ? `${agent.name}が #${order.receiptNo} の確認をお願いしました`
    : `#${order.receiptNo} の確認をお願いします`;
}

/**
 * 確認待ちの注文の並びが変わったときに、読み上げる文。確認待ちが増えたときだけ文を返し、
 * 減ったとき・同じ件数のときは null (読み上げの文を変えない)。
 * 増えたのが 1 件ならその注文の係と受付番号、それ以外は増えた件数だけを伝える。
 */
export function reviewAnnouncement(
  before: readonly OrderSummary[],
  after: readonly OrderSummary[],
): string | null {
  const increase = after.length - before.length;
  if (increase <= 0) return null;
  const known = new Set(before.map((order) => order.id));
  const added = after.filter((order) => !known.has(order.id));
  const [only] = added;
  if (increase === 1 && added.length === 1 && only) return newOrderText(only);
  return `確認待ちが ${increase} 件増えました`;
}
