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
    product_locked: false,
    allocated_quantity: line.quantity,
    allocation_outcome: 'allocated',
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
    ...defined({
      quantity: edit.quantity,
      unit: edit.unit,
      raw_name: edit.raw_name ?? undefined,
      // 回答納期は null で消す
      reply_date: edit.reply_date,
    }),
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
  const lines = detail.lines.map((line) =>
    applyLineEdit(
      line,
      input.lineEdits.find((e) => e.line_no === line.line_no),
      catalog.products,
    ),
  );
  return {
    ...detail,
    ...defined({ order_number: header.order_number, requested_date: header.requested_date }),
    lines,
    customer: customerOf(detail, header.customer_id, catalog.customers),
    review_reasons: [],
  };
}

// 計算に関わる修正か (数量・単位・品番・希望納期・取引先)。品番が決まっていなかった行で品番を選ぶのも含める
function isCalc(input: ApproveInput): boolean {
  const lineCalc = input.lineEdits.some(
    (edit) =>
      edit.product_id !== undefined || edit.quantity !== undefined || edit.unit !== undefined,
  );
  const header = input.headerEdit ?? {};
  return lineCalc || header.customer_id !== undefined || header.requested_date !== undefined;
}

// 回答の文面に出る項目 (回答納期・注文番号) の修正か。回答の下書きができた後 (回答・完了の段階) なら
// 回答係から作り直す (services/backend の orders/edits.py `restart_stage` と同じ)
function isReplyEdit(input: ApproveInput, summary: OrderSummary): boolean {
  if (summary.stage !== 'reply' && summary.stage !== 'done') return false;
  return (
    input.headerEdit?.order_number !== undefined ||
    input.lineEdits.some((edit) => edit.reply_date !== undefined)
  );
}

function nextStage(stage: OrderSummary['stage']): OrderSummary['stage'] {
  return stages[stages.indexOf(stage) + 1] ?? 'done';
}

// services/backend の orders/actions.py `approve` と同じ: needs_review は常に再開 (止まった段階の次と、
// 直した内容からやり直す段階のうち前のほうから)、awaiting_approval は計算に関わる修正ならやり直す
function outcomeOf(summary: OrderSummary, calc: boolean): ApproveResult['outcome'] {
  if (summary.status === 'needs_review') return 'resumed';
  return calc ? 'recomputing' : 'confirmed';
}

function restartStage(input: ApproveInput, summary: OrderSummary): OrderSummary['stage'] | null {
  if (input.headerEdit?.customer_id !== undefined) return 'matching';
  if (isCalc(input)) return 'allocation';
  return isReplyEdit(input, summary) ? 'reply' : null;
}

function earlier(a: OrderSummary['stage'], b: OrderSummary['stage'] | null): OrderSummary['stage'] {
  return b !== null && stages.indexOf(b) < stages.indexOf(a) ? b : a;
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
  const restart = restartStage(input, summary);
  const stage =
    outcome === 'resumed' ? earlier(nextStage(summary.stage), restart) : (restart ?? 'allocation');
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
  const outcome = outcomeOf(summary, restartStage(input, summary) !== null);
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
