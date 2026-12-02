import type {
  Activity,
  ApproveInput,
  ApproveResult,
  CustomerRef,
  OrderDetail,
  OrderSummary,
  Product,
} from './data-source';
import { VersionConflictError } from './data-source';
import type { OperationResult } from './fixture-operations';

// 架空データ版の入口が受ける、注文の確認画面の操作 (承認・差し戻し・再実行)。本物版ではサーバーが行う。

const stages: readonly OrderSummary['stage'][] = [
  'intake',
  'extraction',
  'matching',
  'allocation',
  'reply',
  'done',
];

type Line = OrderDetail['lines'][number];
type LineEdit = ApproveInput['lineEdits'][number];

export interface ReviewOperationResult<T> extends OperationResult<T> {
  readonly detail: OrderDetail;
}

interface Catalog {
  readonly products: readonly Product[];
  readonly customers: readonly CustomerRef[];
}

function checkVersion(summary: OrderSummary, version: number) {
  if (summary.version !== version) throw new VersionConflictError();
}

function activityOf(
  summary: OrderSummary,
  now: Temporal.Instant,
  agentId: string,
  message: string,
): Activity {
  return {
    id: `fixture-${summary.id}-${summary.version}-${now.epochMilliseconds}`,
    at: now.toString(),
    agentId,
    orderId: summary.id,
    message,
  };
}

function withProduct(line: Line, productId: string, products: readonly Product[]): Line {
  const product = products.find((p) => p.id === productId);
  return {
    ...line,
    product_id: productId,
    product_code: product?.code ?? null,
    product_name: product?.name ?? null,
    allocated_quantity: line.quantity,
    candidates: [],
  };
}

// 送られてきた (undefined でない) 値だけを取り出す
function defined<T extends object>(value: T): Partial<T> {
  return Object.fromEntries(Object.entries(value).filter(([, v]) => v !== undefined)) as Partial<T>;
}

function applyLineEdit(line: Line, edit: LineEdit | undefined, products: readonly Product[]): Line {
  if (!edit) return line;
  const next = edit.product_id ? withProduct(line, edit.product_id, products) : line;
  return {
    ...next,
    ...defined({ quantity: edit.quantity, unit: edit.unit, raw_name: edit.raw_name ?? undefined }),
  };
}

function customerOf(
  detail: OrderDetail,
  customerId: string | null | undefined,
  customers: readonly CustomerRef[],
) {
  if (!customerId) return detail.customer;
  return customers.find((c) => c.id === customerId) ?? detail.customer;
}

/** 直した内容を注文の詳細に反映する。 */
export function applyEdits(
  detail: OrderDetail,
  input: ApproveInput,
  catalog: Catalog,
): OrderDetail {
  const header = input.headerEdit ?? {};
  const lines = detail.lines.map((line) => {
    const edited = applyLineEdit(
      line,
      input.lineEdits.find((e) => e.line_no === line.line_no),
      catalog.products,
    );
    const reply = input.replyDates.find((r) => r.lineNo === line.line_no);
    return reply ? { ...edited, reply_date: reply.replyDate } : edited;
  });
  return {
    ...detail,
    ...defined({ order_number: header.order_number, requested_date: header.requested_date }),
    lines,
    customer: customerOf(detail, header.customer_id, catalog.customers),
    review_reasons: [],
  };
}

// 計算に関わる修正か (数量・単位・品番の変更・希望納期・取引先)。品番が決まっていなかった行で候補を選ぶのは含めない
function isCalc(detail: OrderDetail, input: ApproveInput): boolean {
  const lineCalc = input.lineEdits.some((edit) => {
    const before = detail.lines.find((l) => l.line_no === edit.line_no);
    const productChanged = edit.product_id !== undefined && before?.product_id !== null;
    return productChanged || edit.quantity !== undefined || edit.unit !== undefined;
  });
  const header = input.headerEdit ?? {};
  return lineCalc || header.customer_id !== undefined || header.requested_date !== undefined;
}

function nextStage(stage: OrderSummary['stage']): OrderSummary['stage'] {
  return stages[stages.indexOf(stage) + 1] ?? 'done';
}

function outcomeOf(summary: OrderSummary, calc: boolean): ApproveResult['outcome'] {
  if (calc) return 'recomputing';
  return summary.status === 'needs_review' ? 'resumed' : 'confirmed';
}

function nextSummary(
  summary: OrderSummary,
  outcome: ApproveResult['outcome'],
  input: ApproveInput,
  now: Temporal.Instant,
): OrderSummary {
  const base = {
    ...summary,
    version: summary.version + 1,
    updatedAt: now.toString(),
    reviewReason: null,
    batchApprovable: false,
  };
  if (outcome === 'confirmed') return { ...base, status: 'confirmed' };
  const stage =
    outcome === 'resumed'
      ? nextStage(summary.stage)
      : input.headerEdit?.customer_id !== undefined
        ? 'matching'
        : 'allocation';
  return { ...base, stage, status: 'processing', progressText: null };
}

const outcomeMessages: Record<ApproveResult['outcome'], string> = {
  resumed: 'を承認し、次の段階から再開しました',
  confirmed: 'を承認し、確定しました',
  recomputing: 'を直し、やり直しを始めました',
};

function replace(summaries: readonly OrderSummary[], next: OrderSummary): OrderSummary[] {
  return summaries.map((s) => (s.id === next.id ? next : s));
}

/** 承認 (承認して再開・承認・修正して承認・修正して再計算)。 */
export function approveOrder(
  summaries: readonly OrderSummary[],
  summary: OrderSummary,
  detail: OrderDetail,
  input: ApproveInput,
  catalog: Catalog,
  now: Temporal.Instant,
): ReviewOperationResult<ApproveResult> {
  checkVersion(summary, input.version);
  const outcome = outcomeOf(summary, isCalc(detail, input));
  const next = nextSummary(summary, outcome, input, now);
  const edited = {
    ...applyEdits(detail, input, catalog),
    stage: next.stage,
    status: next.status,
    version: next.version,
  };
  return {
    summaries: replace(summaries, next),
    activity: [
      activityOf(next, now, 'manager', `#${summary.receiptNo} ${outcomeMessages[outcome]}`),
    ],
    value: { order: edited, outcome },
    detail: edited,
  };
}

/** 差し戻し。 */
export function rejectOrder(
  summaries: readonly OrderSummary[],
  summary: OrderSummary,
  detail: OrderDetail,
  input: { readonly reason: string; readonly version: number },
  now: Temporal.Instant,
): ReviewOperationResult<OrderDetail> {
  checkVersion(summary, input.version);
  const next: OrderSummary = {
    ...summary,
    status: 'rejected',
    version: summary.version + 1,
    updatedAt: now.toString(),
  };
  const rejected = { ...detail, status: next.status, version: next.version };
  return {
    summaries: replace(summaries, next),
    activity: [
      activityOf(next, now, 'manager', `#${summary.receiptNo} を差し戻しました（${input.reason}）`),
    ],
    value: rejected,
    detail: rejected,
  };
}

/** 失敗した段階の再実行。 */
export function retryOrder(
  summaries: readonly OrderSummary[],
  summary: OrderSummary,
  detail: OrderDetail,
  now: Temporal.Instant,
): ReviewOperationResult<OrderDetail> {
  const next: OrderSummary = {
    ...summary,
    status: 'processing',
    version: summary.version + 1,
    updatedAt: now.toString(),
  };
  const retried = { ...detail, status: next.status, version: next.version };
  return {
    summaries: replace(summaries, next),
    activity: [activityOf(next, now, summary.stage, `#${summary.receiptNo} を再実行しました`)],
    value: retried,
    detail: retried,
  };
}
