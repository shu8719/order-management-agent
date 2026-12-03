import { useId, useState } from 'react';
import type { ApprovalButton } from '../shared/domain/order-edit';
import { rejectReasonError } from '../shared/domain/order-edit';
import './ReviewActions.css';

interface ReviewActionsProps {
  /** 承認のボタン (出さない状態では null) */
  approval: ApprovalButton | null;
  /** 承認できない理由 (空にした項目の入力を求める文)。あれば承認のボタンを押せない */
  blocked: string | null;
  /** 差し戻しを出すか (needs_review・awaiting_approval・failed) */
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

// 承認のボタン (親のフォームの送信)。空にした項目があれば押せず、入力を求める文を説明として結び付け、読み上げる
function ApproveButton({
  approval,
  blocked,
  busy,
}: {
  approval: ApprovalButton;
  blocked: string | null;
  busy: boolean;
}) {
  const blockedId = useId();
  return (
    <>
      {/* 読み上げで知らせるため、文が無いときも置いておく (role="status") */}
      <p id={blockedId} className="review-actions-error" role="status">
        {blocked ?? ''}
      </p>
      <button
        type="submit"
        className="button button-primary"
        disabled={busy || blocked !== null}
        aria-describedby={blocked ? blockedId : undefined}
        data-kind={approval.kind}
      >
        {approval.label}
      </button>
    </>
  );
}

/** 下部の操作。承認のボタンは親のフォームの送信 (type="submit")。 */
export function ReviewActions({
  approval,
  blocked,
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
        {approval && <ApproveButton approval={approval} blocked={blocked} busy={busy} />}
      </div>
    </section>
  );
}
