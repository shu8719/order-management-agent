import type { Product } from '../shared/data/data-source';

export const kindLabels: Record<Product['kind'], string> = {
  stock: '在庫品',
  make_to_order: '受注生産品',
};

/** 数を 3 桁ごとに区切る (例: 1,200) */
export function formatCount(value: number): string {
  return value.toLocaleString('ja-JP');
}

/** 今の在庫数から新しい在庫数への差 (例: +300、−201、0)。今の在庫数が無ければ「新規」 */
export function formatDiff(current: number | null, next: number): string {
  if (current === null) return '新規';
  if (!Number.isFinite(next)) return '';
  const diff = next - current;
  if (diff === 0) return '0';
  return diff > 0 ? `+${formatCount(diff)}` : `−${formatCount(-diff)}`;
}
