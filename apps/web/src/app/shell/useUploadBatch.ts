import { useRef, useState } from 'react';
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
 * まとめて送る注文書の一覧と、選んだ順に 1 枚ずつ送る処理。403 が返ったとき・中止したときは
 * 残りを送らない (今送っている 1 枚は終わるまで待つ)。閉じた (reset) 後に届いた結果は捨てる。
 */
export function useUploadBatch(upload: (file: File) => Promise<DocumentUploadResponse>) {
  const [items, setItems] = useState<readonly BatchItem[]>([]);
  const [selectionError, setSelectionError] = useState<SelectionError | null>(null);
  const [sending, setSending] = useState(false);
  const [finished, setFinished] = useState(false);
  /** 送る処理の番号。reset で進め、古い処理の結果を画面に反映させない */
  const runRef = useRef(0);
  const stopRef = useRef(false);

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

  async function sendWaiting(run: number) {
    const waiting = items.filter((item) => item.status.kind === 'waiting');
    for (const item of waiting) {
      if (stopRef.current) break;
      setStatus(item.id, { kind: 'sending' });
      const status = await sendOne(item.file);
      if (runRef.current !== run) return;
      setStatus(item.id, status);
      if (status.kind === 'forbidden') break;
    }
    markRestNotSent();
  }

  async function submit() {
    if (items.length === 0) {
      if (selectionError === null) setSelectionError({ kind: 'missing' });
      return;
    }
    const run = ++runRef.current;
    stopRef.current = false;
    setSending(true);
    setFinished(false);
    try {
      await sendWaiting(run);
    } finally {
      if (runRef.current === run) {
        setSending(false);
        setFinished(true);
      }
    }
  }

  /** 残りを送らない。今送っている 1 枚は終わるまで待つ */
  function stop() {
    stopRef.current = true;
  }

  function reset() {
    runRef.current += 1;
    stopRef.current = true;
    setItems([]);
    setSelectionError(null);
    setSending(false);
    setFinished(false);
  }

  const summary = finished && items.length > 0 ? batchSummaryText(summarizeBatch(items)) : null;

  return { items, selectionError, sending, summary, select, submit, stop, reset };
}
