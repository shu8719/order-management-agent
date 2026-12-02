import type { AgentId, AgentStatus } from '../domain/agent-state';
import type { OrderSummary } from '../data/data-source';

/** 係の名前と仕事の説明 (docs/spec/ui-spec.md 2 章、見た目の設計書のモック)。 */
export const agentLabels: Record<AgentId, { readonly name: string; readonly role: string }> = {
  intake: { name: '受付係', role: '書類の種類を見分ける' },
  extraction: { name: '読取係', role: '注文の中身を読む' },
  matching: { name: '照合係', role: '品番を探して当てる' },
  allocation: { name: '在庫係', role: '在庫を確かめて確保' },
  reply: { name: '回答係', role: '納期の回答を書く' },
};

export const managerRole = '最後に確認して承認';

/** 係の状態の表記。 */
export const agentStatusLabels: Record<AgentStatus, string> = {
  working: '作業中',
  waiting: '確認待ち',
  done: '完了',
  idle: '待機',
};

/** 注文の状態の表記 (docs/spec/ui-spec.md 2 章)。 */
export const orderStatusLabels: Record<OrderSummary['status'], string> = {
  queued: '順番待ち',
  processing: '作業中',
  needs_review: '確認待ち',
  awaiting_approval: '最終承認待ち',
  confirmed: '確定',
  rejected: '差し戻し',
  failed: '失敗',
};

/** 活動ログの agentId (係の ID か manager) の表記。知らない ID はそのまま出す。 */
export function agentName(agentId: string): string {
  if (agentId === 'manager') return '課長';
  return agentId in agentLabels ? agentLabels[agentId as AgentId].name : agentId;
}
