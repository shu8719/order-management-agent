import type { OrderSummary } from '../shared/data/data-source';
import type { AgentState, ManagerState } from '../shared/domain/agent-state';
import { agentIds } from '../shared/domain/agent-state';
import { agentLabels } from '../shared/ui/agent-labels';

// 机の吹き出しの文を作る。

function nextDeskName(state: AgentState): string {
  const next = agentIds[agentIds.indexOf(state.agent) + 1];
  return next ? agentLabels[next].name : '課長';
}

function primaryText(primary: OrderSummary): string {
  const detail =
    primary.status === 'needs_review'
      ? (primary.reviewReason ?? '確認をお願いします')
      : (primary.progressText ?? '作業しています');
  return `#${primary.receiptNo} ${detail}`;
}

/** 吹き出しの主な作業 1 行。 */
export function workerText(state: AgentState): string {
  const { primary, recentlyFinished } = state;
  if (primary) return primaryText(primary);
  if (recentlyFinished) {
    return `#${recentlyFinished.receiptNo} を${nextDeskName(state)}へ渡しました`;
  }
  return '次の注文を待っています';
}

/** 課長の机の吹き出し。 */
export function managerText({ needsReview, awaitingApproval }: ManagerState): string {
  if (needsReview + awaitingApproval === 0) return '確認待ちの注文はありません';
  return `止まった注文 ${needsReview}件・最終承認待ち ${awaitingApproval}件`;
}
