import type { Customer, CustomerInput, TenantSettings } from '../shared/data/data-source';

type ReviewCriteria = TenantSettings['review_criteria'];

/** 確認の基準の入力欄の値 (確信度・似ている度合い・1位と2位の差は %、数量は倍) */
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
    margin: String(Math.round(criteria.match_margin_min * 100)),
    ratio: String(criteria.quantity_ratio_max),
  };
}

// 0〜100 の整数の % を割合にする。範囲の外や空なら null
function percent(text: string): number | null {
  const value = Number(text);
  if (text.trim() === '' || !Number.isInteger(value) || value < 0 || value > 100) return null;
  return value / 100;
}

// 1 より大きく 100 以下の倍。範囲の外や空なら null
function ratio(text: string): number | null {
  const value = Number(text);
  if (text.trim() === '' || !Number.isFinite(value) || value <= 1 || value > 100) return null;
  return value;
}

/** 入力欄の値を確認の基準に戻す。どれかが範囲の外や空なら null (保存できない)。 */
export function criteriaOf(fields: CriteriaFields): ReviewCriteria | null {
  const values = [
    percent(fields.confidence),
    percent(fields.similarity),
    percent(fields.margin),
    ratio(fields.ratio),
  ];
  const [confidence, similarity, margin, quantity] = values;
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
