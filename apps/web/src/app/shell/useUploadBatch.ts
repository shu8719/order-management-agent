import { useState } from 'react';
import {
  ForbiddenError,
  UploadRejectedError,
  type DocumentUploadResponse,
} from '../shared/data/data-source';
import {
  batchSummaryText,
  createBatch,
  maxBatchFiles,
  summarizeBatch,
  type BatchItem,
  type BatchItemStatus,
} from '../shared/domain/upload-batch';

/** 選び方そのものの問題 (一覧の行ではなく、入力欄に出す) */
export type SelectionError =
  { readonly kind: 'missing' } | { readonly kind: 'tooMany'; readonly count: number };

/** 送った結果を行の状態にする。理由の分からない失敗はその 1 枚だけ failed にする */
function statusOfError(error: unknown): BatchItemStatus {
  if (error instanceof ForbiddenError) return { kind: 'forbidden' };
  if (error instanceof UploadRejectedError) return { kind: 'rejected', code: error.code };
  return { kind: 'failed' };
}

function statusOfResponse(response: DocumentUploadResponse): BatchItemStatus {
  return response.duplicate
    ? { kind: 'duplicate', receiptNo: response.receipt_no, orderId: response.order_id }
    : { kind: 'received', receiptNo: response.receipt_no };
}

/**
 * まとめて送る注文書の一覧と、選んだ順に 1 枚ずつ送る処理。403 が返ったら残りは送らない。
 */
export function useUploadBatch(upload: (file: File) => Promise<DocumentUploadResponse>) {
  const [items, setItems] = useState<readonly BatchItem[]>([]);
  const [selectionError, setSelectionError] = useState<SelectionError | null>(null);
  const [sending, setSending] = useState(false);
  const [finished, setFinished] = useState(false);

  function select(fileList: FileList | null) {
    const files = Array.from(fileList ?? []);
    setFinished(false);
    if (files.length > maxBatchFiles) {
      setItems([]);
      setSelectionError({ kind: 'tooMany', count: files.length });
      return;
    }
    setSelectionError(null);
    setItems(createBatch(files));
  }

  function setStatus(id: number, status: BatchItemStatus) {
    setItems((current) => current.map((item) => (item.id === id ? { ...item, status } : item)));
  }

  function markRestNotSent() {
    setItems((current) =>
      current.map((item) =>
        item.status.kind === 'waiting' ? { ...item, status: { kind: 'notSent' } } : item,
      ),
    );
  }

  async function sendOne(file: File): Promise<BatchItemStatus> {
    try {
      return statusOfResponse(await upload(file));
    } catch (error) {
      return statusOfError(error);
    }
  }

  async function sendWaiting() {
    for (const item of items) {
      if (item.status.kind !== 'waiting') continue;
      setStatus(item.id, { kind: 'sending' });
      const status = await sendOne(item.file);
      setStatus(item.id, status);
      if (status.kind === 'forbidden') {
        markRestNotSent();
        return;
      }
    }
  }

  async function submit() {
    if (items.length === 0) {
      if (selectionError === null) setSelectionError({ kind: 'missing' });
      return;
    }
    setSending(true);
    setFinished(false);
    try {
      await sendWaiting();
    } finally {
      setSending(false);
      setFinished(true);
    }
  }

  function reset() {
    setItems([]);
    setSelectionError(null);
    setFinished(false);
  }

  const summary = finished && items.length > 0 ? batchSummaryText(summarizeBatch(items)) : null;

  return { items, selectionError, sending, summary, select, submit, reset };
}
