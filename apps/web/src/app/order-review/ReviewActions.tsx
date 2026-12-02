import { useId, useState } from 'react';
import type { ApprovalButton } from '../shared/domain/order-edit';
import { rejectReasonError } from '../shared/domain/order-edit';
import './ReviewActions.css';

interface ReviewActionsProps {
  /** 承認のボタン (出さない状態では null) */
  approval: ApprovalButton | null;
  /** 差し戻しを出すか (needs_review と awaiting_approval) */
  canReject: boolean;
  /** 再実行を出すか (failed) */
  canRetry: boolean;
  busy: boolean;
  onReject: (reason: string) => void;
  onRetry: () => void;
}

// 差し戻し。理由が必須で、理由が空なら押せない。理由の欄を空のまま離れると aria-invalid で知らせる
function RejectForm({ busy, onReject }: { busy: boolean; onReject: (reason: string) => void }) {
  const reasonId = useId();
  const errorId = useId();
  const [reason, setReason] = useState('');
  const [touched, setTouched] = useState(false);
  const error = rejectReasonError(reason);
  const showError = touched && error !== null;
  return (
    <div className="review-actions-reject">
      <label htmlFor={reasonId}>差し戻す理由</label>
      <textarea
        id={reasonId}
        className="input review-actions-reason"
        rows={2}
        value={reason}
        aria-invalid={showError}
        aria-describedby={showError ? errorId : undefined}
        onChange={(event) => setReason(event.currentTarget.value)}
        onBlur={() => setTouched(true)}
      />
      {showError && (
        <p id={errorId} className="review-actions-error">
          {error}
        </p>
      )}
      <button
        type="button"
        className="button button-secondary"
        disabled={error !== null || busy}
        onClick={() => onReject(reason.trim())}
      >
        差し戻す
      </button>
    </div>
  );
}

/** 下部の操作。承認のボタンは親のフォームの送信 (type="submit")。 */
export function ReviewActions({
  approval,
  canReject,
  canRetry,
  busy,
  onReject,
  onRetry,
}: ReviewActionsProps) {
  const titleId = useId();
  return (
    <section className="review-actions" aria-labelledby={titleId}>
      <h3 id={titleId} className="visually-hidden">
        操作
      </h3>
      {canReject && <RejectForm busy={busy} onReject={onReject} />}
      <div className="review-actions-main">
        {canRetry && (
          <button type="button" className="button button-primary" disabled={busy} onClick={onRetry}>
            再実行
          </button>
        )}
        {approval && (
          <button
            type="submit"
            className="button button-primary"
            disabled={busy}
            data-kind={approval.kind}
          >
            {approval.label}
          </button>
        )}
      </div>
    </section>
  );
}
