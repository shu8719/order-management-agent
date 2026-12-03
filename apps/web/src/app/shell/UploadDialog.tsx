import { useId, useState, type Ref, type SubmitEvent } from 'react';
import { Link } from 'react-router';
import { useDataSource } from '../shared/data/data-source-context';
import {
  ForbiddenError,
  UploadRejectedError,
  type DocumentUploadResponse,
} from '../shared/data/data-source';
import { checkUploadFile, uploadAccept, type UploadRejectCode } from '../shared/domain/upload';
import { forbiddenMessage } from '../shared/ui/forbidden-message';
import { uploadRejectMessages } from '../shared/ui/order-labels';
import './UploadDialog.css';

interface UploadDialogProps {
  ref: Ref<HTMLDialogElement>;
  /** 閉じる (ボタン、既存の注文へのリンク)。親が close() を呼ぶ */
  onClose: () => void;
}

type Outcome =
  | { readonly kind: 'idle' }
  | { readonly kind: 'missing' }
  | { readonly kind: 'forbidden' }
  | { readonly kind: 'rejected'; readonly code: UploadRejectCode }
  | { readonly kind: 'received'; readonly response: DocumentUploadResponse };

const idle: Outcome = { kind: 'idle' };

// 送って断られたときの結果。理由の分からない失敗は投げ直す
function outcomeOfError(error: unknown): Outcome {
  if (error instanceof ForbiddenError) return { kind: 'forbidden' };
  if (error instanceof UploadRejectedError) return { kind: 'rejected', code: error.code };
  throw error;
}

function errorMessage(outcome: Outcome): string | null {
  if (outcome.kind === 'missing') return 'ファイルを選んでください';
  if (outcome.kind === 'forbidden') return forbiddenMessage;
  return outcome.kind === 'rejected' ? uploadRejectMessages[outcome.code] : null;
}

function UploadResult({ outcome, onClose }: { outcome: Outcome; onClose: () => void }) {
  if (outcome.kind !== 'received') return null;
  const { duplicate, receipt_no: receiptNo, order_id: orderId } = outcome.response;
  if (!duplicate) {
    return <p className="upload-dialog-message">注文書を受け付けました（#{receiptNo}）</p>;
  }
  return (
    <p className="upload-dialog-message">
      この注文書はすでに受信しています
      <Link to={`/orders/${orderId}/review`} onClick={onClose}>
        #{receiptNo} の確認画面へ
      </Link>
    </p>
  );
}

/**
 * 注文書のアップロード (モーダルの <dialog>)。種類と 20MB は送る前に確かめる (使い勝手のためで、
 * 正本はサーバー)。30 ページの上限などサーバーのエラーは、理由の文にして出す。
 */
export function UploadDialog({ ref, onClose }: UploadDialogProps) {
  const dataSource = useDataSource();
  const titleId = useId();
  const inputId = useId();
  const errorId = useId();
  const [file, setFile] = useState<File | null>(null);
  const [sending, setSending] = useState(false);
  const [outcome, setOutcome] = useState<Outcome>(idle);

  async function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!file) {
      setOutcome({ kind: 'missing' });
      return;
    }
    const code = checkUploadFile(file);
    if (code !== null) {
      setOutcome({ kind: 'rejected', code });
      return;
    }
    setSending(true);
    try {
      setOutcome({ kind: 'received', response: await dataSource.uploadDocument(file) });
    } catch (error) {
      setOutcome(outcomeOfError(error));
    } finally {
      setSending(false);
    }
  }

  const rejected = errorMessage(outcome);

  return (
    <dialog
      ref={ref}
      className="modal-dialog"
      aria-labelledby={titleId}
      onClose={() => setOutcome(idle)}
    >
      <form className="modal-dialog-body" onSubmit={(event) => void handleSubmit(event)}>
        <h2 id={titleId} className="modal-dialog-title">
          注文書をアップロード
        </h2>
        <p className="upload-dialog-note">PDF・PNG・JPEG・TIFF、1 ファイル 20MB・30 ページまで</p>
        <div className="upload-dialog-field">
          <label htmlFor={inputId}>注文書のファイル</label>
          <input
            id={inputId}
            type="file"
            accept={uploadAccept}
            aria-invalid={rejected !== null}
            aria-describedby={rejected ? errorId : undefined}
            onChange={(event) => {
              setFile(event.currentTarget.files?.[0] ?? null);
              setOutcome(idle);
            }}
          />
        </div>
        <div aria-live="polite">
          {rejected && (
            <p id={errorId} className="upload-dialog-error">
              {rejected}
            </p>
          )}
          <UploadResult outcome={outcome} onClose={onClose} />
        </div>
        <div className="modal-dialog-actions">
          <button type="button" className="button button-secondary" onClick={onClose}>
            閉じる
          </button>
          <button type="submit" className="button button-primary" disabled={sending}>
            送信
          </button>
        </div>
      </form>
    </dialog>
  );
}
