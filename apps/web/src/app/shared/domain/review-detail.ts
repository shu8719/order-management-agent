import type { OrderSummary } from '../data/data-source';
import { agentIds, type AgentId } from './agent-state';

// 注文の確認画面の、段階の進み具合・係のせりふ・確認が必要な明細。

export type StageState = 'done' | 'stopped' | 'working' | 'failed' | 'pending';

const finished: ReadonlySet<OrderSummary['status']> = new Set(['awaiting_approval', 'confirmed']);

const currentState: Partial<Record<OrderSummary['status'], StageState>> = {
  queued: 'working',
  processing: 'working',
  needs_review: 'stopped',
  rejected: 'stopped',
  failed: 'failed',
};

function stateAt(
  index: number,
  current: number,
  allDone: boolean,
  status: OrderSummary['status'],
): StageState {
  if (allDone || index < current) return 'done';
  if (index > current) return 'pending';
  return currentState[status] ?? 'working';
}

/** 受付・読取・照合・在庫・回答の各段階の状態。今の段階より前は終わった、後はまだ。 */
export function stageProgress(
  stage: OrderSummary['stage'],
  status: OrderSummary['status'],
): { readonly stage: AgentId; readonly state: StageState }[] {
  const current = agentIds.indexOf(stage as AgentId);
  const allDone = finished.has(status) || stage === 'done';
  return agentIds.map((agent, index) => ({
    stage: agent,
    state: stateAt(index, current, allDone, status),
  }));
}

const maxSentences = 2;

/** 文の終わり (句点・感嘆符・疑問符) で区切る。区切りの記号は前の文に残す。 */
function sentences(text: string): string[] {
  return text.match(/[^。！？]+[。！？]?/g) ?? [];
}

/**
 * 止まった係のせりふ。1 つ目の理由を 2 文までにしてせりふにし、残りの理由は表の行の強調で示す。
 * 文は理由の文 (review_reasons) をそのまま使う。
 */
export function speechOf(reasons: readonly string[]): { speech: string | null; rest: string[] } {
  const [first, ...rest] = reasons;
  if (first === undefined) return { speech: null, rest: [] };
  return { speech: sentences(first).slice(0, maxSentences).join(''), rest };
}

/** 引当が数量に足りないか */
export function isShort(line: {
  readonly quantity: number | null;
  readonly allocated_quantity: number | null;
}): boolean {
  const { quantity, allocated_quantity: allocated } = line;
  return quantity !== null && allocated !== null && allocated < quantity;
}

export type LineIssue = 'unmatched' | 'shortage' | 'low-confidence';

/** 確信度がこれ未満の項目は、確認が必要 (設定の確認の基準の初期値) */
export const confidenceThreshold = 0.8;

/** 確認が必要な明細か。品番が決まらない・在庫が足りない・確信度が低い、の順に見る。 */
export function lineIssue(line: {
  readonly product_id: string | null;
  readonly quantity: number | null;
  readonly allocated_quantity: number | null;
  readonly confidence: Readonly<Record<string, number>>;
}): LineIssue | null {
  if (line.product_id === null) return 'unmatched';
  if (isShort(line)) return 'shortage';
  const low = Object.values(line.confidence).some((value) => value < confidenceThreshold);
  return low ? 'low-confidence' : null;
}
