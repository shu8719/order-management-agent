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

/**
 * 在庫係が引当を済ませたか (在庫係で止まった、または回答係より先へ進んだ)。
 * 済ませる前の明細は、引当が無くても足りないとは言わない
 */
export function allocationRan(order: {
  readonly stage: OrderSummary['stage'];
  readonly status: OrderSummary['status'];
}): boolean {
  if (order.stage === 'allocation') return order.status === 'needs_review';
  return order.stage === 'reply' || order.stage === 'done';
}

interface StockLine {
  readonly quantity: number | null;
  readonly allocated_quantity: number | null;
  /** 品目の在庫の行 (OrderLineOut.stock)。在庫の行が無い品目は null */
  readonly stock?: object | null;
}

/**
 * 引当が数量に足りないか。在庫係が 1 つも引き当てなかった在庫品 (引当が無く在庫の行がある) は、
 * 在庫係が済んでいれば (allocated) 引当 0 として数える
 */
export function isShort(line: StockLine, allocated = false): boolean {
  const got = line.allocated_quantity ?? unallocatedOf(line, allocated);
  return line.quantity !== null && got !== null && got < line.quantity;
}

// 引当が無い明細の引当の数。在庫係が済んだ在庫品なら 0、ほかは分からない (null)
function unallocatedOf(line: StockLine, allocated: boolean): number | null {
  return allocated && line.stock ? 0 : null;
}

export type LineIssue = 'unmatched' | 'shortage' | 'low-confidence';

/** 確信度がこれ未満の項目は、確認が必要 (設定の確認の基準の初期値) */
export const confidenceThreshold = 0.8;

/**
 * 確認が必要な明細か。品番が決まらない・在庫が足りない・確信度が低い、の順に見る。
 * allocated は在庫係が引当を済ませたか (allocationRan)
 */
export function lineIssue(
  line: StockLine & {
    readonly product_id: string | null;
    readonly confidence: Readonly<Record<string, number>>;
  },
  allocated = false,
): LineIssue | null {
  if (line.product_id === null) return 'unmatched';
  if (isShort(line, allocated)) return 'shortage';
  const low = Object.values(line.confidence).some((value) => value < confidenceThreshold);
  return low ? 'low-confidence' : null;
}
