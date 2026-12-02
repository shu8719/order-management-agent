import type { OrderSummary } from '../data/data-source';
import type { UploadRejectCode } from '../domain/upload';
import { agentLabels } from './agent-labels';

/** 受信方法の表記 (このアプリの受信方法に FAX は無い)。 */
export const sourceLabels: Record<OrderSummary['source'], string> = {
  upload: 'アップロード',
  email: 'メール',
};

/** 担当 (係名・課長)。進行中はその段階の係、最終承認待ちは課長。終わった注文は担当なし (—)。 */
export function assigneeOf(summary: Pick<OrderSummary, 'stage' | 'status'>): string {
  if (summary.status === 'awaiting_approval') return '課長';
  const inProgress = ['queued', 'processing', 'needs_review'].includes(summary.status);
  return inProgress && summary.stage !== 'done' ? agentLabels[summary.stage].name : '—';
}

/** 金額 (例: ¥48,600)。無ければ —。 */
export function formatYen(amount: number | null): string {
  return amount === null ? '—' : `¥${amount.toLocaleString('ja-JP')}`;
}

/** アップロードを断った理由の文 (docs/spec/ui-spec.md 3.8)。 */
export const uploadRejectMessages: Record<UploadRejectCode, string> = {
  unsupported_type: 'この形式のファイルは受け付けられません。PDF・PNG・JPEG・TIFF を選んでください',
  too_large: 'ファイルが 20MB を超えています',
  too_many_pages: 'ページ数が 30 ページを超えています',
  unreadable_pdf: 'PDF を読み取れませんでした。ファイルが壊れていないか確かめてください',
  empty: 'ファイルが空です',
  image_too_large: '画像が大きすぎます (1 ページ 2,500 万画素まで)',
};
