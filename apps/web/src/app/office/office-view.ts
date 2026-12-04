import type { Activity, OrderSummary, Role, Stats } from '../shared/data/data-source';
import type { AgentState, AgentStatus, ManagerState } from '../shared/domain/agent-state';
import { waitSeconds, type ReviewQueue } from '../shared/domain/review-queue';
import { formatDuration, formatWait } from '../shared/time/duration';
import { formatTokyoTime } from '../shared/time/tokyo-time';
import { agentLabels, agentName, managerRole, orderStatusLabels } from '../shared/ui/agent-labels';
import type { ActivityLogEntry } from './ActivityLog';
import type { AgentOrderItem } from './AgentOrdersDialog';
import { managerText, workerText } from './desk-text';
import type { ReviewQueueItem } from './ReviewQueuePanel';

// AIオフィスの部品に渡す表示用の値を、購読した値から作る。

const none = '—';
const unknownCustomer = '取引先不明';

export interface StatItem {
  readonly label: string;
  readonly value: string;
  readonly note: string;
  readonly attention?: boolean;
}

function orNone<T>(value: T | null | undefined, format: (value: T) => string): string {
  return value === null || value === undefined ? none : format(value);
}

/** 上段の 4 つの数字。本日の受信・無修正承認率・平均処理時間は StatsDoc、確認待ちは orderSummaries から。 */
export function statItems(stats: Stats | null, queue: ReviewQueue): StatItem[] {
  const today: Partial<Stats> = stats ?? {};
  return [
    {
      label: '本日の受信',
      value: orNone(today.received, (n) => `${n}件`),
      note: `アップロード ${orNone(today.receivedUpload, String)}・メール ${orNone(today.receivedEmail, String)}`,
    },
    {
      label: '無修正承認率',
      value: orNone(today.noEditApprovalRate, (rate) => `${Math.round(rate * 100)}%`),
      note: '人が修正せずに承認できた割合',
    },
    {
      label: '確認待ち',
      value: `${queue.count}件`,
      note: `最長 ${orNone(queue.longestWaitSeconds, formatWait)}`,
      attention: queue.count > 0,
    },
    {
      label: '平均処理時間',
      value: orNone(today.avgSeconds, formatDuration),
      note: '受信から確定まで',
    },
  ];
}

export interface DeskView {
  readonly name: string;
  readonly role: string;
  readonly status: AgentStatus;
  readonly text: string;
  readonly others: number;
}

export function workerDesk(state: AgentState): DeskView {
  const { name, role } = agentLabels[state.agent];
  const text = workerText(state);
  return {
    name,
    role,
    status: state.status,
    text,
    others: state.others,
  };
}

/** 課長の机。名前は approver・admin には「課長（あなた）」、viewer には「課長」。 */
export function managerDesk(manager: ManagerState, role: Role): DeskView {
  const name = role === 'viewer' ? '課長' : '課長（あなた）';
  const status: AgentStatus =
    manager.needsReview + manager.awaitingApproval > 0 ? 'waiting' : 'idle';
  const text = managerText(manager);
  return {
    name,
    role: managerRole,
    status,
    text,
    others: 0,
  };
}

function reviewReason(summary: OrderSummary): string {
  if (summary.status === 'awaiting_approval') return '最終承認待ち';
  return summary.reviewReason ?? '確認が必要です';
}

/** この秒数以上待たせた確認待ちは、待ち時間を強調する。 */
const lateWaitSeconds = 15 * 60;

export function reviewItems(
  orders: readonly OrderSummary[],
  now: Temporal.Instant,
): ReviewQueueItem[] {
  return orders.map((order) => ({
    id: order.id,
    receiptNo: order.receiptNo,
    customerName: order.customerName ?? unknownCustomer,
    reason: reviewReason(order),
    wait: formatWait(waitSeconds(order, now)),
    late: waitSeconds(order, now) >= lateWaitSeconds,
  }));
}

export function activityEntries(activity: readonly Activity[]): ActivityLogEntry[] {
  return activity.map((entry) => ({
    id: entry.id,
    at: entry.at,
    time: formatTokyoTime(entry.at),
    agent: agentName(entry.agentId),
    message: entry.message,
  }));
}

/** 係の注文一覧に出す、その段階にいる注文 (進行中に、順番待ちを足す)。 */
export function heldOrders(
  summaries: readonly OrderSummary[],
  state: AgentState | undefined,
): AgentOrderItem[] {
  if (!state) return [];
  const queued = summaries.filter((s) => s.stage === state.agent && s.status === 'queued');
  return [...state.orders, ...queued].map((order) => ({
    id: order.id,
    receiptNo: order.receiptNo,
    customerName: order.customerName ?? unknownCustomer,
    detail: [orderStatusLabels[order.status], order.progressText].filter(Boolean).join('・'),
  }));
}
