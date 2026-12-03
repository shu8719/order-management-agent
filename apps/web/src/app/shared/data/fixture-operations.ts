import type {
  Activity,
  BatchApproveItem,
  BatchApproveResult,
  DocumentUploadResponse,
  ExportRecord,
  OrderSummary,
} from './data-source';
import { UploadRejectedError } from './data-source';

// 架空データ版の入口が受ける操作 (まとめて承認・CSV 出力・アップロード)。本物版ではサーバーが行う。

export interface OperationResult<T> {
  readonly summaries: OrderSummary[];
  readonly activity: Activity[];
  readonly value: T;
}

function activityOf(
  summary: OrderSummary,
  now: Temporal.Instant,
  agentId: string,
  message: string,
): Activity {
  return {
    id: `fixture-${summary.id}-${summary.version}-${now.epochMilliseconds}`,
    at: now.toString(),
    agentId,
    orderId: summary.id,
    message,
  };
}

type SkipReason = BatchApproveResult['skipped'][number]['reason'];

// API と同じ理由 (最終承認待ちでない注文も not_batch_approvable)
function skipReason(summary: OrderSummary | undefined, item: BatchApproveItem): SkipReason | null {
  if (!summary) return 'not_found';
  if (summary.status !== 'awaiting_approval') return 'not_batch_approvable';
  if (!summary.batchApprovable) return 'not_batch_approvable';
  return summary.version === item.version ? null : 'version_conflict';
}

/** まとめて承認。問題なしで、版番号が同じ注文だけを確定にする。 */
export function approveBatch(
  summaries: readonly OrderSummary[],
  items: readonly BatchApproveItem[],
  now: Temporal.Instant,
): OperationResult<BatchApproveResult> {
  const byId = new Map(summaries.map((s) => [s.id, s]));
  const confirmed: OrderSummary[] = [];
  const skipped: BatchApproveResult['skipped'] = [];
  for (const item of items) {
    const summary = byId.get(item.orderId);
    const reason = skipReason(summary, item);
    if (reason !== null || !summary) {
      skipped.push({ order_id: item.orderId, reason: reason ?? 'not_found' });
      continue;
    }
    confirmed.push({
      ...summary,
      status: 'confirmed',
      version: summary.version + 1,
      updatedAt: now.toString(),
    });
  }
  const updated = new Map(confirmed.map((s) => [s.id, s]));
  return {
    summaries: summaries.map((s) => updated.get(s.id) ?? s),
    activity: confirmed.map((s) =>
      activityOf(s, now, 'manager', `#${s.receiptNo} をまとめて承認し、確定しました`),
    ),
    value: { confirmed: confirmed.map((s) => s.id), skipped },
  };
}

/** CSV の中身 (架空データ版。本物版の列と文字コードは設定に従う)。 */
export function exportCsv(orders: readonly OrderSummary[]): string {
  const header = '受付番号,取引先,明細数,金額';
  const rows = orders.map((o) =>
    [o.receiptNo, o.customerName ?? '', o.lineCount, o.amount ?? ''].join(','),
  );
  return [header, ...rows].join('\r\n') + '\r\n';
}

export function newExport(count: number, now: Temporal.Instant, sequence: number): ExportRecord {
  return {
    id: `fixture-export-${sequence}`,
    created_at: now.toString(),
    encoding: 'shift_jis',
    order_count: count,
    reflected_in_import_id: null,
  };
}

// ファイル名でサーバーの判定を模擬する (30 ページ超、読めない PDF)
const serverRejections: readonly [string, UploadRejectedError['code']][] = [
  ['too-many-pages', 'too_many_pages'],
  ['unreadable', 'unreadable_pdf'],
];

/**
 * アップロード。同じ注文書 (ファイル名と大きさが同じ) をもう一度送ると duplicate: true で既存の注文を返す。
 * 新しい注文書は、受付係の作業中の注文になる。
 */
export function upload(
  summaries: readonly OrderSummary[],
  received: ReadonlyMap<string, DocumentUploadResponse>,
  file: File,
  now: Temporal.Instant,
): OperationResult<DocumentUploadResponse> {
  const rejection = serverRejections.find(([marker]) => file.name.includes(marker));
  if (rejection) throw new UploadRejectedError(rejection[1]);
  const existing = received.get(`${file.name}:${file.size}`);
  if (existing) {
    return { summaries: [...summaries], activity: [], value: { ...existing, duplicate: true } };
  }
  const receiptNo = Math.max(1000, ...summaries.map((s) => s.receiptNo)) + 1;
  const summary: OrderSummary = {
    id: `upload-${receiptNo}`,
    receiptNo,
    customerName: null,
    receivedAt: now.toString(),
    source: 'upload',
    lineCount: 1,
    amount: null,
    stage: 'intake',
    status: 'processing',
    progressText: '注文書を1件受け取りました',
    reviewReason: null,
    updatedAt: now.toString(),
    batchApprovable: false,
    version: 1,
  };
  return {
    summaries: [...summaries, summary],
    activity: [activityOf(summary, now, 'intake', `#${receiptNo} の注文書を受け取りました`)],
    value: {
      document_id: `document-${receiptNo}`,
      duplicate: false,
      order_id: summary.id,
      receipt_no: receiptNo,
    },
  };
}
