import type { OrderSummary } from '../data/data-source';

// 係 (エージェント) の状態は保存されない。画面が orderSummaries から計算する (docs/prd.md 「5. 係の状態の計算規則」)。

/** 処理の順に並べた 5 つの係。係の ID は注文の stage と同じ値。 */
export const agentIds = ['intake', 'extraction', 'matching', 'allocation', 'reply'] as const;

export type AgentId = (typeof agentIds)[number];

export type AgentStatus = 'working' | 'waiting' | 'done' | 'idle';

export interface AgentState {
  readonly agent: AgentId;
  readonly status: AgentStatus;
  /** その段階にいる進行中 (processing か needs_review) の注文。優先度の高い順 */
  readonly orders: readonly OrderSummary[];
  /** 吹き出しに出す、優先度の一番高い注文 */
  readonly primary: OrderSummary | null;
  /** 吹き出しの「ほか N 件」の N */
  readonly others: number;
  /** 直近 (10 分以内) にこの段階を終えた注文のうち、いちばん新しいもの */
  readonly recentlyFinished: OrderSummary | null;
}

export interface ManagerState {
  readonly needsReview: number;
  readonly awaitingApproval: number;
}

const recentMinutes = 10;

const stageOrder = [...agentIds, 'done'] as const;

function isInProgress(summary: OrderSummary): boolean {
  return summary.status === 'processing' || summary.status === 'needs_review';
}

/**
 * 注文の優先度の比較。確認待ち (needs_review) を先にし、同じなら待ち時間の長い (updatedAt の古い) 順、
 * それも同じなら注文番号の小さい順にする (同じ入力から必ず同じ並びにするため)。
 */
export function compareByPriority(a: OrderSummary, b: OrderSummary): number {
  const review = Number(b.status === 'needs_review') - Number(a.status === 'needs_review');
  if (review !== 0) return review;
  const age = Temporal.Instant.compare(a.updatedAt, b.updatedAt);
  return age !== 0 ? age : a.receiptNo - b.receiptNo;
}

function statusOf(orders: readonly OrderSummary[], finished: OrderSummary | null): AgentStatus {
  if (orders.some((o) => o.status === 'needs_review')) return 'waiting';
  if (orders.length > 0) return 'working';
  return finished ? 'done' : 'idle';
}

// 段階を終えた時刻はデータに無い。次の段階にいる注文 (回答係なら stage が done の注文) の
// updatedAt が直近 10 分以内 (ちょうど 10 分を含む) なら、この段階を直近に終えたとみなす。
function recentlyFinishedAt(
  summaries: readonly OrderSummary[],
  agent: AgentId,
  now: Temporal.Instant,
): OrderSummary | null {
  const nextStage = stageOrder[stageOrder.indexOf(agent) + 1];
  const since = now.subtract({ minutes: recentMinutes });
  const finished = summaries
    .filter((s) => s.stage === nextStage && Temporal.Instant.compare(s.updatedAt, since) >= 0)
    .sort(
      (a, b) => Temporal.Instant.compare(b.updatedAt, a.updatedAt) || a.receiptNo - b.receiptNo,
    );
  return finished[0] ?? null;
}

export function deriveAgentStates(
  summaries: readonly OrderSummary[],
  now: Temporal.Instant,
): AgentState[] {
  return agentIds.map((agent) => {
    const orders = summaries
      .filter((s) => s.stage === agent && isInProgress(s))
      .sort(compareByPriority);
    const recentlyFinished = recentlyFinishedAt(summaries, agent, now);
    return {
      agent,
      status: statusOf(orders, recentlyFinished),
      orders,
      primary: orders[0] ?? null,
      others: Math.max(orders.length - 1, 0),
      recentlyFinished,
    };
  });
}

/** 課長の机に出す件数 (needs_review と awaiting_approval)。 */
export function deriveManagerState(summaries: readonly OrderSummary[]): ManagerState {
  return {
    needsReview: summaries.filter((s) => s.status === 'needs_review').length,
    awaitingApproval: summaries.filter((s) => s.status === 'awaiting_approval').length,
  };
}
