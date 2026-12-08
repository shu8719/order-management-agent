import { Link } from 'react-router';
import type { BatchItem, BatchItemStatus } from '../shared/domain/upload-batch';
import { forbiddenMessage } from '../shared/ui/forbidden-message';
import { uploadRejectMessages } from '../shared/ui/order-labels';

interface UploadBatchListProps {
  items: readonly BatchItem[];
  /** 重複の行を確認画面へのリンクにするか。送信中はリンクにしない (閉じると残りが送られなくなる) */
  linksEnabled: boolean;
  /** 重複の行のリンクを押したとき (ダイアログを閉じる) */
  onNavigate: () => void;
}

type Kind = BatchItemStatus['kind'];
type StatusOf<K extends Kind> = Extract<BatchItemStatus, { kind: K }>;

/** 行の状態の文 */
const statusMessages: { [K in Kind]: (status: StatusOf<K>) => string } = {
  waiting: () => '待機中',
  sending: () => '送信中…',
  received: (status) => `受け付けました（#${status.receiptNo}）`,
  duplicate: () => 'この注文書はすでに受信しています',
  rejected: (status) => uploadRejectMessages[status.code],
  forbidden: () => forbiddenMessage,
  failed: () => '送れませんでした。通信を確かめてください',
  notSent: () => '送っていません',
};

function messageOf<S extends BatchItemStatus>(status: S): string {
  return (statusMessages[status.kind] as (status: S) => string)(status);
}

function isProblem(status: BatchItemStatus): boolean {
  return status.kind === 'rejected' || status.kind === 'forbidden' || status.kind === 'failed';
}

interface DuplicateTargetProps {
  status: StatusOf<'duplicate'>;
  linkEnabled: boolean;
  onNavigate: () => void;
}

/** 重複の行の、すでに受信した注文。送信中は番号だけを出す */
function DuplicateTarget({ status, linkEnabled, onNavigate }: DuplicateTargetProps) {
  if (!linkEnabled) return <span>#{status.receiptNo}</span>;
  return (
    <Link to={`/orders/${status.orderId}/review`} onClick={onNavigate}>
      #{status.receiptNo} の確認画面へ
    </Link>
  );
}

/** まとめて送るファイルの一覧。1 行 = ファイル名と、その状態の文。空なら出さない */
export function UploadBatchList({ items, linksEnabled, onNavigate }: UploadBatchListProps) {
  if (items.length === 0) return null;
  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- スクロールする一覧は、キーボードで届くよう tabindex=0 が要る (axe: scrollable-region-focusable)
    <ol className="upload-batch-list" aria-label="送るファイルの一覧" tabIndex={0}>
      {items.map(({ id, file, status }) => (
        <li key={id} className="upload-batch-item">
          <span className="upload-batch-name">{file.name}</span>
          <span className="upload-batch-status" data-problem={isProblem(status) || undefined}>
            <span>{messageOf(status)}</span>
            {status.kind === 'duplicate' && (
              <DuplicateTarget status={status} linkEnabled={linksEnabled} onNavigate={onNavigate} />
            )}
          </span>
        </li>
      ))}
    </ol>
  );
}
