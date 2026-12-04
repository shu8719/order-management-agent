import type { Customer, CustomerInput, TenantSettings } from '../shared/data/data-source';

type ReviewCriteria = TenantSettings['review_criteria'];

/**
 * 確認の基準の入力欄の値 (確信度・似ている度合い・1位と2位の差は %、数量は倍)。
 * 1位と2位の差は小数1桁の % まで (意味のある差は 0.4〜0.9% のあたり)、ほかの % は整数
 */
export interface CriteriaFields {
  readonly confidence: string;
  readonly similarity: string;
  readonly margin: string;
  readonly ratio: string;
}

export function criteriaFieldsOf(criteria: ReviewCriteria): CriteriaFields {
  return {
    confidence: String(Math.round(criteria.extraction_confidence_min * 100)),
    similarity: String(Math.round(criteria.match_similarity_min * 100)),
    margin: String(Math.round(criteria.match_margin_min * 1000) / 10),
    ratio: String(criteria.quantity_ratio_max),
  };
}

// 0〜100 の % (小数 `decimals` 桁まで) を割合にする。範囲の外・桁が多い・空なら null
function percent(text: string, decimals = 0): number | null {
  const pattern = decimals > 0 ? new RegExp(`^\\d+(\\.\\d{1,${decimals}})?$`) : /^\d+$/;
  const value = Number(text);
  if (!pattern.test(text.trim()) || value > 100) return null;
  const scale = 10 ** decimals;
  return Math.round(value * scale) / (100 * scale);
}

// 1 より大きく 100 以下の倍。範囲の外や空なら null
function ratio(text: string): number | null {
  const value = Number(text);
  if (text.trim() === '' || !Number.isFinite(value) || value <= 1 || value > 100) return null;
  return value;
}

/**
 * 入力欄の値を確認の基準に戻す。どれかが範囲の外や空なら null (保存できない)。
 * 欄の値が `base` を表示した値のままなら、`base` の値をそのまま使う (API で入れた 0.0355 などを、
 * 表示で丸めた値で書き戻さない)
 */
export function criteriaOf(fields: CriteriaFields, base: ReviewCriteria): ReviewCriteria | null {
  const shown = criteriaFieldsOf(base);
  function read(
    key: keyof CriteriaFields,
    original: number,
    parse: (text: string) => number | null,
  ) {
    return fields[key] === shown[key] ? original : parse(fields[key]);
  }
  const confidence = read('confidence', base.extraction_confidence_min, (t) => percent(t));
  const similarity = read('similarity', base.match_similarity_min, (t) => percent(t));
  const margin = read('margin', base.match_margin_min, (t) => percent(t, 1));
  const quantity = read('ratio', base.quantity_ratio_max, ratio);
  if (confidence == null || similarity == null || margin == null || quantity == null) return null;
  return {
    extraction_confidence_min: confidence,
    match_similarity_min: similarity,
    match_margin_min: margin,
    quantity_ratio_max: quantity,
  };
}

/** CSV に出せる列 (この並びで出す) */
export const csvColumnChoices = [
  '受付番号',
  '受信日時',
  '取引先',
  '注文番号',
  '品番',
  '品名',
  '数量',
  '単位',
  '単価',
  '金額',
  '希望納期',
  '回答納期',
] as const;

/** 列を足す・外す。選んだ列は、選べる列の並びに揃える。 */
export function toggleColumn(
  selected: readonly string[],
  column: string,
  checked: boolean,
): string[] {
  const next = new Set(selected);
  if (checked) next.add(column);
  else next.delete(column);
  return csvColumnChoices.filter((choice) => next.has(choice));
}

/** 取引先を足すフォームの入力欄の値 */
export interface CustomerFields {
  readonly code: string;
  readonly name: string;
  readonly email: string;
}

/**
 * コードと名前が、一覧の取引先と重なるか。backend (PUT /customers) と同じく、前後の空白を除いて比べ、
 * 大文字小文字を区別する (C001 と c001 は別のコード)
 */
export function customerDuplicatesOf(
  customers: readonly Customer[],
  fields: CustomerFields,
): { readonly code: boolean; readonly name: boolean } {
  const code = fields.code.trim();
  const name = fields.name.trim();
  return {
    code: customers.some((customer) => customer.code.trim() === code),
    name: customers.some((customer) => customer.name.trim() === name),
  };
}

/**
 * 足す取引先 (PUT /customers の 1 件。ID は持たない)。コード (必須・一覧の中で重ならない) と
 * 名前 (必須・重ならない) が揃わなければ null。メールが空なら null にする
 */
export function newCustomerOf(
  customers: readonly Customer[],
  fields: CustomerFields,
): CustomerInput | null {
  const code = fields.code.trim();
  const name = fields.name.trim();
  const duplicates = customerDuplicatesOf(customers, fields);
  const blocked = [code === '', name === '', duplicates.code, duplicates.name];
  if (blocked.some(Boolean)) return null;
  return { code, name, email: fields.email.trim() || null, fax: null };
}

type ColumnMap = TenantSettings['inventory_column_map'];

/** 在庫の取り込みの列の対応の入力欄の値 (空の欄は「自動で探す」) */
export interface ColumnMapFields {
  readonly code: string;
  readonly quantity: string;
  readonly sheet: string;
  readonly headerRow: string;
}

export function columnMapFieldsOf(map: ColumnMap): ColumnMapFields {
  return {
    code: map.code ?? '',
    quantity: map.quantity ?? '',
    sheet: map.sheet ?? '',
    headerRow: map.header_row == null ? '' : String(map.header_row),
  };
}

/**
 * 入力欄の値を列の対応に戻す。空の欄は送らない (サーバーは空の文字を断るので、自動に戻す)。
 * 見出しの行が 1 以上の整数でなければ null (保存できない)
 */
export function columnMapOf(fields: ColumnMapFields): ColumnMap | null {
  const row = fields.headerRow.trim();
  if (!/^([1-9]\d*)?$/.test(row)) return null;
  const map: ColumnMap = {};
  for (const key of ['code', 'quantity', 'sheet'] as const) {
    const text = fields[key].trim();
    if (text !== '') map[key] = text;
  }
  if (row !== '') map.header_row = Number(row);
  return map;
}
