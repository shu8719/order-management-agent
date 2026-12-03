import type { IncomingStock, OrderDetail, OrderSummary } from '../data/data-source';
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

type Outcome = OrderDetail['lines'][number]['allocation_outcome'];

/** 確認できる (直せる・回答納期を入れられる) 注文の状態 */
export function isReviewable(status: OrderSummary['status']): boolean {
  return status === 'needs_review' || status === 'awaiting_approval';
}

const replyDateOutcomes: ReadonlySet<Outcome> = new Set<Outcome>([
  'short',
  'no_inventory_info',
  'too_late',
  'no_lead_time',
]);

/**
 * 回答納期を人が決める明細か。在庫係の結果 (allocation_outcome) が、在庫が足りない・在庫情報が無い・
 * 製作日数を足すと間に合わない・製作日数が無い、のどれか (在庫係は「回答納期を決めてください」で止める)
 */
export function needsReplyDate(line: { readonly allocation_outcome: Outcome }): boolean {
  return replyDateOutcomes.has(line.allocation_outcome);
}

export type LineIssue = 'unmatched' | 'shortage' | 'low-confidence';

/** 確信度がこれ未満の項目は、確認が必要 (設定の確認の基準の初期値) */
export const confidenceThreshold = 0.8;

/**
 * 確認が必要な明細か。品番が決まらない・在庫が足りない・確信度が低い、の順に見る。
 * 在庫が足りないかは在庫係の結果 (short) だけで決め (引当の数から推し量らない)、確認できる注文
 * (needs_review・awaiting_approval) でだけ言う
 */
export function lineIssue(
  line: {
    readonly product_id: string | null;
    readonly allocation_outcome: Outcome;
    readonly confidence: Readonly<Record<string, number>>;
  },
  status: OrderSummary['status'],
): LineIssue | null {
  if (line.product_id === null) return 'unmatched';
  if (line.allocation_outcome === 'short' && isReviewable(status)) return 'shortage';
  const low = Object.values(line.confidence).some((value) => value < confidenceThreshold);
  return low ? 'low-confidence' : null;
}

/**
 * 明細の品目の入荷予定と、ほかの注文の仮引当 (OrderLineOut.stock)。在庫の行がある品目の明細だけ、
 * 行番号ごと。画面は在庫が足りない明細で出す
 */
export function incomingOf(detail: OrderDetail): Record<number, IncomingStock> {
  return Object.fromEntries(
    detail.lines.flatMap((line) =>
      line.stock
        ? [
            [
              line.line_no,
              { arrivals: line.stock.incoming, provisional: line.stock.provisional_others },
            ],
          ]
        : [],
    ),
  );
}
