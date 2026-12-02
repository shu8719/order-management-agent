import type { TenantSettings } from '../shared/data/data-source';

type ReviewCriteria = TenantSettings['review_criteria'];

/** 確認の基準の入力欄の値 (確信度と似ている度合いは %、数量は倍) */
export interface CriteriaFields {
  readonly confidence: string;
  readonly similarity: string;
  readonly ratio: string;
}

export function criteriaFieldsOf(criteria: ReviewCriteria): CriteriaFields {
  return {
    confidence: String(Math.round(criteria.extraction_confidence_min * 100)),
    similarity: String(Math.round(criteria.match_similarity_min * 100)),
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
  const values = [percent(fields.confidence), percent(fields.similarity), ratio(fields.ratio)];
  const [confidence, similarity, quantity] = values;
  if (confidence == null || similarity == null || quantity == null) return null;
  return {
    extraction_confidence_min: confidence,
    match_similarity_min: similarity,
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
