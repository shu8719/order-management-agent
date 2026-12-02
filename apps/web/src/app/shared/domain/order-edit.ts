import type { components } from '../contract/api';
import type { OrderSummary } from '../data/data-source';

// 注文の確認画面で直す内容と、承認のボタンの出し分け (docs/prd.md 「注文の確認」の表)。

export interface LineDraft {
  readonly lineNo: number;
  readonly productId: string | null;
  readonly productCode: string | null;
  readonly quantity: number | null;
  readonly unit: string | null;
  /** 品名の表記 (読取)。計算に関わらない */
  readonly rawName: string;
  /** 回答納期 (在庫が足りずに止まった明細で人が入れる)。計算に関わらない */
  readonly replyDate: string | null;
}

export interface HeaderDraft {
  readonly customerId: string | null;
  /** 注文番号。計算に関わらない */
  readonly orderNumber: string | null;
  readonly requestedDate: string | null;
}

export interface OrderDraft {
  readonly header: HeaderDraft;
  readonly lines: readonly LineDraft[];
}

export interface Changes {
  readonly changed: boolean;
  /** 計算に関わる項目 (数量・品番・単位・希望納期・取引先) を 1 つでも直したか */
  readonly calc: boolean;
  /** 直した明細の行番号 */
  readonly changedLines: readonly number[];
  readonly customerChanged: boolean;
}

const lineFields = ['productId', 'quantity', 'unit', 'rawName', 'replyDate'] as const;
const calcHeaderFields = ['customerId', 'requestedDate'] as const;
const headerFields = [...calcHeaderFields, 'orderNumber'] as const;

function differs<T>(a: T, b: T, fields: readonly (keyof T)[]): boolean {
  return fields.some((field) => a[field] !== b[field]);
}

// 計算に関わる明細の修正。品番が決まっていなかった行で候補を選ぶのは、止まった理由の解消なので含めない
function calcLineChange(before: LineDraft, line: LineDraft): boolean {
  const productChanged = before.productId !== null && before.productId !== line.productId;
  return productChanged || before.quantity !== line.quantity || before.unit !== line.unit;
}

/** 元の内容と比べて、直した項目を調べる。 */
export function changesOf(original: OrderDraft, draft: OrderDraft): Changes {
  const pairs = draft.lines.map((line) => ({
    line,
    before: original.lines.find((l) => l.lineNo === line.lineNo) ?? line,
  }));
  const changedLines = pairs
    .filter(({ line, before }) => differs(before, line, lineFields))
    .map(({ line }) => line.lineNo);
  const calc =
    pairs.some(({ line, before }) => calcLineChange(before, line)) ||
    differs(original.header, draft.header, calcHeaderFields);
  return {
    changed: changedLines.length > 0 || differs(original.header, draft.header, headerFields),
    calc,
    changedLines,
    customerChanged: original.header.customerId !== draft.header.customerId,
  };
}

export type ApprovalKind = 'resume' | 'approve' | 'recompute';

export interface ApprovalButton {
  readonly kind: ApprovalKind;
  readonly label: string;
}

function awaitingLabel(changes: Changes): string {
  if (!changes.changed) return '承認';
  if (changes.changedLines.length === 0) return '修正して承認';
  return `${changes.changedLines.join('・')}行目を修正して承認`;
}

/**
 * 承認のボタン。needs_review は「承認して再開」、awaiting_approval は「承認」で、
 * 計算に関わる項目を直したら「修正して再計算」、awaiting_approval で関わらない項目だけなら
 * 「{N}行目を修正して承認」。ほかの状態では出さない (null)。
 */
export function approvalButton(
  status: OrderSummary['status'],
  changes: Changes,
): ApprovalButton | null {
  if (status !== 'needs_review' && status !== 'awaiting_approval') return null;
  if (changes.calc) return { kind: 'recompute', label: '修正して再計算' };
  if (status === 'needs_review') return { kind: 'resume', label: '承認して再開' };
  return { kind: 'approve', label: awaitingLabel(changes) };
}

/** 修正して再計算で、やり直す段階 (取引先なら照合係から、ほかは在庫係から)。 */
export function restartStageOf(changes: Changes): 'matching' | 'allocation' {
  return changes.customerChanged ? 'matching' : 'allocation';
}

type LineEdit = components['schemas']['LineEdit'];
type HeaderEdit = components['schemas']['HeaderEdit'];

export interface Edits {
  readonly lineEdits: readonly LineEdit[];
  readonly headerEdit: HeaderEdit | null;
  /** 回答納期 (contract の LineEdit にまだ無いので、別に持つ) */
  readonly replyDates: readonly { readonly lineNo: number; readonly replyDate: string | null }[];
}

const lineEditFields = [
  ['productId', 'product_id'],
  ['quantity', 'quantity'],
  ['unit', 'unit'],
  ['rawName', 'raw_name'],
] as const;

const headerEditFields = [
  ['customerId', 'customer_id'],
  ['orderNumber', 'order_number'],
  ['requestedDate', 'requested_date'],
] as const;

// 直した項目だけを、API の名前にして取り出す
function changedFields<T, K extends keyof T>(
  before: T,
  after: T,
  fields: readonly (readonly [K, string])[],
): Record<string, T[K]> {
  return Object.fromEntries(
    fields.filter(([key]) => before[key] !== after[key]).map(([key, name]) => [name, after[key]]),
  );
}

function lineEditOf(before: LineDraft, line: LineDraft): LineEdit | null {
  const changed = changedFields(before, line, lineEditFields);
  return Object.keys(changed).length > 0 ? { line_no: line.lineNo, ...changed } : null;
}

function headerEditOf(before: HeaderDraft, header: HeaderDraft): HeaderEdit | null {
  const changed: HeaderEdit = changedFields(before, header, headerEditFields);
  return Object.keys(changed).length > 0 ? changed : null;
}

/** 承認のリクエストに付ける修正。直した行と項目だけを送る。 */
export function editsOf(original: OrderDraft, draft: OrderDraft): Edits {
  const pairs = draft.lines.map((line) => ({
    line,
    before: original.lines.find((l) => l.lineNo === line.lineNo) ?? line,
  }));
  return {
    lineEdits: pairs.flatMap(({ line, before }) => lineEditOf(before, line) ?? []),
    headerEdit: headerEditOf(original.header, draft.header),
    replyDates: pairs
      .filter(({ line, before }) => before.replyDate !== line.replyDate)
      .map(({ line }) => ({ lineNo: line.lineNo, replyDate: line.replyDate })),
  };
}

/** 差し戻しの理由の検証。空なら、入力を求める文を返す。 */
export function rejectReasonError(reason: string): string | null {
  return reason.trim() === '' ? '差し戻す理由を入力してください' : null;
}
