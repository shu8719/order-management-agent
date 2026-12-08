import { checkUploadFile, type UploadRejectCode } from './upload';

/** 1 回に送れるファイルの数の上限。 */
export const maxBatchFiles = 50;

/** まとめて送るときの 1 ファイルの状態。 */
export type BatchItemStatus =
  | { readonly kind: 'waiting' }
  | { readonly kind: 'sending' }
  | { readonly kind: 'received'; readonly receiptNo: number }
  | { readonly kind: 'duplicate'; readonly receiptNo: number; readonly orderId: string }
  | { readonly kind: 'rejected'; readonly code: UploadRejectCode }
  | { readonly kind: 'forbidden' }
  | { readonly kind: 'failed' }
  | { readonly kind: 'notSent' };

export interface BatchItem {
  /** 選んだ順の番号 (0 から)。 */
  readonly id: number;
  readonly file: File;
  readonly status: BatchItemStatus;
}

export interface BatchSummary {
  readonly total: number;
  readonly received: number;
  readonly duplicate: number;
  /** 断られた・権限が無い・理由の分からない失敗。 */
  readonly failed: number;
  /** まだ送っていない (待機中・送信中・送らずに止めた)。 */
  readonly notSent: number;
}

/** 選んだファイルを一覧にする。送る前の確認 (種類・空・20MB) で断るものは、その場で理由を付ける。 */
export function createBatch(files: readonly File[]): BatchItem[] {
  return files.map((file, id) => {
    const code = checkUploadFile(file);
    return { id, file, status: code === null ? { kind: 'waiting' } : { kind: 'rejected', code } };
  });
}

export function summarizeBatch(items: readonly BatchItem[]): BatchSummary {
  const count = (kinds: readonly BatchItemStatus['kind'][]) =>
    items.filter((item) => kinds.includes(item.status.kind)).length;
  return {
    total: items.length,
    received: count(['received']),
    duplicate: count(['duplicate']),
    failed: count(['rejected', 'forbidden', 'failed']),
    notSent: count(['waiting', 'sending', 'notSent']),
  };
}

export function batchSummaryText(summary: BatchSummary): string {
  const { total, received, duplicate, failed, notSent } = summary;
  const text = `${total}件中 ${received}件受付、${duplicate}件重複、${failed}件送れず`;
  return notSent > 0 ? `${text}、${notSent}件未送信` : text;
}
