import type { InvalidRowsError, RowFieldError } from '../data/data-source';

// 品番マスタ・取引先・在庫数の登録を断られた (422) ときの文 (ui-spec 2 章)。
// サーバーの msg は画面に出さない。行の位置・項目・種類 (type) と、送った値から文を作る。

/** 項目の名前 (API の項目名 → 画面の名前)。ここに無い項目は「内容」として扱う */
export type FieldLabels = Readonly<Record<string, string>>;

export const productFieldLabels: FieldLabels = {
  code: '品番',
  name: '品名',
  unit: '単位',
  unit_price: '単価',
  kind: '種類',
  lead_time_days: '製作日数',
};

export const customerFieldLabels: FieldLabels = {
  code: '取引先コード',
  name: '取引先の名前',
  email: '注文を受けるメールアドレス',
};

export const inventoryFieldLabels: FieldLabels = {
  product_id: '品番',
  on_hand: '在庫数',
};

const unknownText = '内容を受け付けられませんでした';

const numberText = (label: string) => `${label}は 0 以上の整数にしてください`;

// 送った値によらず、項目で決まる文
const fixedTexts: Readonly<Record<string, (label: string) => string>> = {
  kind: () => '種類は「在庫品」か「受注生産品」にしてください',
  product_id: () => 'この品番はマスタにありません',
  unit_price: numberText,
  lead_time_days: numberText,
  on_hand: numberText,
};

interface NamedField {
  readonly field: string;
  readonly label: string;
}

// 画面に名前のある項目か (無ければ null)
function namedField(error: RowFieldError, labels: FieldLabels): NamedField | null {
  if (error.field === null) return null;
  const label = labels[error.field];
  return label === undefined ? null : { field: error.field, label };
}

function valueOf(row: unknown, field: string): unknown {
  return typeof row === 'object' && row !== null
    ? (row as Record<string, unknown>)[field]
    : undefined;
}

// 文字の項目 (品番・品名・単位など)。空なら入力を求め、空でない品番・コードを断られたら重なり
function textFieldText({ field, label }: NamedField, type: string, value: unknown): string {
  if (typeof value === 'string' && value.trim() === '') return `${label}を入力してください`;
  if (field === 'code' && type === 'value_error') return `${label}がほかの行と重なっています`;
  return `${label}を受け付けられませんでした`;
}

// 1 件の誤りの文。sent は送った行 (空か重なりかを分けるのに使う)
function fieldText(error: RowFieldError, labels: FieldLabels, sent: unknown): string {
  const named = namedField(error, labels);
  if (named === null) return unknownText;
  if (error.type === 'missing') return `${named.label}がありません`;
  const fixed = fixedTexts[named.field];
  if (fixed) return fixed(named.label);
  return textFieldText(named, error.type, valueOf(sent, named.field));
}

/**
 * 断られた行の文の一覧。rowNoOf を渡すと「{N}行目: 」を付ける (N は rowNoOf が返す、画面での行番号)。
 * 同じ文は 1 つにまとめる。
 */
export function rowErrorLines(
  error: InvalidRowsError,
  labels: FieldLabels,
  sent: readonly unknown[],
  rowNoOf?: (index: number) => number,
): string[] {
  const lines = error.rows.map((row) => {
    const text = fieldText(row, labels, row.index === null ? undefined : sent[row.index]);
    return rowNoOf && row.index !== null ? `${rowNoOf(row.index)}行目: ${text}` : text;
  });
  return [...new Set(lines)];
}
