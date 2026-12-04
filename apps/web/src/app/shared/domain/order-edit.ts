import type { components } from '../contract/api';
import type { OrderSummary } from '../data/data-source';

// 注文の確認画面で直す内容と、承認のボタンの出し分け (docs/prd.md 「注文の確認」の表)。

export interface LineDraft {
  readonly lineNo: number;
  readonly productId: string | null;
  readonly productCode: string | null;
  /** 品番を人が選んだか (承認で選ぶと true になる)。単位を直したとき照合からやり直すかの判定に使う */
  readonly productLocked: boolean;
  readonly quantity: number | null;
  readonly unit: string | null;
  /** 品名の表記 (読取)。計算に関わらない */
  readonly rawName: string;
  /** 回答納期 (在庫が足りずに止まった明細で人が入れる)。最終承認待ちで直すと回答係から作り直す */
  readonly replyDate: string | null;
}

export interface HeaderDraft {
  readonly customerId: string | null;
  /** 注文番号。最終承認待ちで直すと回答係から作り直す */
  readonly orderNumber: string | null;
  readonly requestedDate: string | null;
}

export interface OrderDraft {
  readonly header: HeaderDraft;
  readonly lines: readonly LineDraft[];
}

/** 承認でやり直す段階 (services/backend の orders/edits.py `restart_stage` と同じ判定)。 */
export type RestartStage = 'matching' | 'allocation' | 'reply';

export interface Changes {
  readonly changed: boolean;
  /**
   * 計算に関わる項目 (数量・品番・単位・希望納期・取引先。awaiting_approval では回答の文面に出る
   * 回答納期・注文番号も) を 1 つでも直したか
   */
  readonly calc: boolean;
  /** 直した明細の行番号 */
  readonly changedLines: readonly number[];
  /** やり直す段階 (計算に関わる修正が無ければ null) */
  readonly restart: RestartStage | null;
}

const lineFields = ['productId', 'quantity', 'unit', 'rawName', 'replyDate'] as const;
const calcHeaderFields = ['customerId', 'requestedDate'] as const;
const headerFields = [...calcHeaderFields, 'orderNumber'] as const;

function differs<T>(a: T, b: T, fields: readonly (keyof T)[]): boolean {
  return fields.some((field) => a[field] !== b[field]);
}

/** 注文が今どこにいるか (承認でどこから再開するかを決める)。 */
export type OrderPosition = Pick<OrderSummary, 'status' | 'stage'>;

// needs_review でここに止まった注文は、承認すると在庫係かそれより前から再開する
const resumesUpToAllocation: readonly OrderSummary['stage'][] = [
  'intake',
  'extraction',
  'matching',
];

// 品番が決まっていなかった行で品番を選ぶのは、まだ引き当てていないので在庫係からやり直す。ただし
// needs_review で照合以前に止まった注文は、どのみち在庫係より前から再開するので計算に関わる修正に
// しない (「承認して再開」のまま。services/backend の orders/actions.py `approve` と同じ結果)
function choosingRestarts(position: OrderPosition): boolean {
  return !(position.status === 'needs_review' && resumesUpToAllocation.includes(position.stage));
}

// 単位を直したら、品番を人が決めていない明細は照合からやり直す (単位が品番の選び分けに効くため。
// services/backend の orders/edits.py `restart_stage` と同じ判定)。人が選んだ品番 (productLocked)、
// または同じ承認で品番を選んだ (変えた) 明細は、その品番を照合が変えないので、在庫係からでよい
function unitRestartsMatching(before: LineDraft, line: LineDraft): boolean {
  return before.unit !== line.unit && !before.productLocked && before.productId === line.productId;
}

// 計算に関わる明細の修正
function calcLineChange(before: LineDraft, line: LineDraft, position: OrderPosition): boolean {
  const productChanged =
    before.productId !== line.productId &&
    (before.productId !== null || choosingRestarts(position));
  return productChanged || before.quantity !== line.quantity || before.unit !== line.unit;
}

// 照合からやり直す修正: 取引先、または品番を人が決めていない明細の単位
function restartsMatching(original: OrderDraft, draft: OrderDraft): boolean {
  return (
    original.header.customerId !== draft.header.customerId ||
    linePairs(original, draft).some(({ line, before }) => unitRestartsMatching(before, line))
  );
}

// 回答の文面に出る項目 (回答納期・注文番号) の修正。最終承認待ちの注文は回答の下書きができて
// いるので、回答係から作り直す (確定する前に、下書きを直したデータに合わせる)。needs_review では
// 「承認して再開」のまま (回答係より前で止まった注文は、回答係がこれから直した値で作る)
function replyChange(original: OrderDraft, draft: OrderDraft, position: OrderPosition): boolean {
  if (position.status !== 'awaiting_approval') return false;
  return (
    original.header.orderNumber !== draft.header.orderNumber ||
    linePairs(original, draft).some(({ line, before }) => before.replyDate !== line.replyDate)
  );
}

// やり直す段階。複数に当たれば、いちばん前の段階
function restartOf(
  original: OrderDraft,
  draft: OrderDraft,
  position: OrderPosition,
): RestartStage | null {
  if (restartsMatching(original, draft)) return 'matching';
  if (
    linePairs(original, draft).some(({ line, before }) => calcLineChange(before, line, position)) ||
    differs(original.header, draft.header, calcHeaderFields)
  ) {
    return 'allocation';
  }
  return replyChange(original, draft, position) ? 'reply' : null;
}

/** 元の内容と比べて、直した項目を調べる。`position` は注文の今の状態と段階。 */
export function changesOf(
  original: OrderDraft,
  draft: OrderDraft,
  position: OrderPosition,
): Changes {
  const pairs = linePairs(original, draft);
  const changedLines = pairs
    .filter(({ line, before }) => differs(before, line, lineFields))
    .map(({ line }) => line.lineNo);
  const restart = restartOf(original, draft, position);
  return {
    changed: changedLines.length > 0 || differs(original.header, draft.header, headerFields),
    calc: restart !== null,
    changedLines,
    restart,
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

/**
 * 修正して再計算で、やり直す段階 (取引先・(品番を人が決めていない明細の) 単位なら照合係から、数量・品番・希望納期なら在庫係から、
 * 回答納期・注文番号だけなら回答係から)。やり直さない修正なら null。
 */
export function restartStageOf(changes: Changes): RestartStage | null {
  return changes.restart;
}

type LineEdit = components['schemas']['LineEdit'];
type HeaderEdit = components['schemas']['HeaderEdit'];

export interface Edits {
  readonly lineEdits: readonly LineEdit[];
  readonly headerEdit: HeaderEdit | null;
}

// 直した項目と API の名前。回答納期は null (消す) も送れるが、ほかの項目は null を送れない (422)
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

// 空にした (null か空文字) か
function isBlank(value: unknown): boolean {
  return value === null || value === '';
}

// 直した項目だけを、API の名前にして取り出す。空にした項目は送らない (承認は blankFieldsMessage で止める)
function changedFields<T, K extends keyof T>(
  before: T,
  after: T,
  fields: readonly (readonly [K, string])[],
): Record<string, T[K]> {
  return Object.fromEntries(
    fields
      .filter(([key]) => before[key] !== after[key] && !isBlank(after[key]))
      .map(([key, name]) => [name, after[key]]),
  );
}

function lineEditOf(before: LineDraft, line: LineDraft): LineEdit | null {
  const changed = {
    ...changedFields(before, line, lineEditFields),
    // 回答納期だけは、消した (null) ことも送る
    ...(before.replyDate !== line.replyDate && { reply_date: line.replyDate }),
  };
  return Object.keys(changed).length > 0 ? { line_no: line.lineNo, ...changed } : null;
}

function headerEditOf(before: HeaderDraft, header: HeaderDraft): HeaderEdit | null {
  const changed: HeaderEdit = changedFields(before, header, headerEditFields);
  return Object.keys(changed).length > 0 ? changed : null;
}

function linePairs(original: OrderDraft, draft: OrderDraft) {
  return draft.lines.map((line) => ({
    line,
    before: original.lines.find((l) => l.lineNo === line.lineNo) ?? line,
  }));
}

/**
 * 承認のリクエストに付ける修正。直した行と項目だけを送る。
 * null を送るのは回答納期を消したときだけで、ほかの項目を空にしても送らない。
 */
export function editsOf(original: OrderDraft, draft: OrderDraft): Edits {
  return {
    lineEdits: linePairs(original, draft).flatMap(
      ({ line, before }) => lineEditOf(before, line) ?? [],
    ),
    headerEdit: headerEditOf(original.header, draft.header),
  };
}

const headerLabels: Readonly<Record<keyof HeaderDraft, string>> = {
  customerId: '取引先',
  orderNumber: '注文番号',
  requestedDate: '希望納期',
};

const lineLabels = {
  productId: '品番',
  quantity: '数量',
  unit: '単位',
  rawName: '品名',
} as const satisfies Partial<Record<keyof LineDraft, string>>;

// 元は値があったのに、空にした項目の名前
function blankedKeys<T, K extends keyof T>(before: T, after: T, keys: readonly K[]): K[] {
  return keys.filter((key) => !isBlank(before[key]) && isBlank(after[key]));
}

// 空の項目のうち、承認を止めるもの: 元は値があったのに空にした項目と、品番がある明細の数量
// (元から空でも。在庫係が引き当てられないため)
function blankLineKeys(before: LineDraft, line: LineDraft): (keyof typeof lineLabels)[] {
  const keys = Object.keys(lineLabels) as (keyof typeof lineLabels)[];
  const blank = new Set(blankedKeys(before, line, keys));
  if (line.productId !== null && line.quantity === null) blank.add('quantity');
  return keys.filter((key) => blank.has(key));
}

/**
 * 元は値があった項目 (回答納期のほか) を空にしていたら、または品番がある明細の数量が空なら、
 * 承認を止めて入力を求める文 (例: 「注文番号、2行目の数量を入力してください」)。無ければ null。
 */
export function blankFieldsMessage(original: OrderDraft, draft: OrderDraft): string | null {
  const header = blankedKeys(
    original.header,
    draft.header,
    Object.keys(headerLabels) as (keyof HeaderDraft)[],
  ).map((key) => headerLabels[key]);
  const lines = linePairs(original, draft).flatMap(({ line, before }) =>
    blankLineKeys(before, line).map((key) => `${line.lineNo}行目の${lineLabels[key]}`),
  );
  const labels = [...header, ...lines];
  return labels.length === 0 ? null : `${labels.join('、')}を入力してください`;
}

/** 差し戻しの理由の検証。空なら、入力を求める文を返す。 */
export function rejectReasonError(reason: string): string | null {
  return reason.trim() === '' ? '差し戻す理由を入力してください' : null;
}
