import { useRef, useState, type SubmitEvent } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import type { BatchApproveResult, OrderDetail, OrderSummary } from '../shared/data/data-source';
import { useOrderSummaries } from '../shared/data/use-subscriptions';
import { batchSelectable } from '../shared/domain/batch-approval';
import { reviewQueue, waitSeconds } from '../shared/domain/review-queue';
import { useNow } from '../shared/time/clock-context';
import { forbiddenMessageOf } from '../shared/ui/forbidden-message';
import { formatWait } from '../shared/time/duration';
import { BatchApproveDialog } from './BatchApproveDialog';
import { ReviewList, type ReviewItem } from './ReviewList';
import './ReviewsPage.css';

function toItem(order: OrderSummary, now: Temporal.Instant, canApprove: boolean): ReviewItem {
  return {
    id: order.id,
    receiptNo: order.receiptNo,
    customerName: order.customerName ?? '取引先不明',
    reason:
      order.status === 'awaiting_approval'
        ? '最終承認待ち'
        : (order.reviewReason ?? '確認が必要です'),
    wait: formatWait(waitSeconds(order, now)),
    selectable: canApprove && batchSelectable(order),
  };
}

function resultMessage(result: BatchApproveResult): string {
  const confirmed = `${result.confirmed.length}件を確定しました`;
  if (result.skipped.length === 0) return confirmed;
  return `${confirmed}。${result.skipped.length}件はほかの担当者が先に更新したなどの理由で承認できませんでした`;
}

/**
 * 確認待ち。途中で止まった注文 (needs_review、理由付き) と最終承認待ち (awaiting_approval) を分け、
 * 待ち時間の長い順に並べる。問題なしの最終承認待ちは、明細と原本を確かめてまとめて承認できる。
 */
export function ReviewsPage() {
  const dataSource = useDataSource();
  const canApprove = dataSource.getCurrentUser().role !== 'viewer';
  const summaries = useOrderSummaries();
  const now = useNow();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [details, setDetails] = useState<readonly OrderDetail[] | null>(null);
  const [approving, setApproving] = useState(false);
  const [message, setMessage] = useState('');

  const queue = reviewQueue(summaries, now);
  const stopped = queue.orders.filter((o) => o.status === 'needs_review');
  const awaiting = queue.orders.filter((o) => o.status === 'awaiting_approval');
  // 選んだ注文のうち、今もまとめて承認できるもの (一覧の順)
  const chosen = awaiting.filter((o) => selected.has(o.id) && batchSelectable(o));

  function toggle(id: string, checked: boolean) {
    const next = new Set(selected);
    if (checked) next.add(id);
    else next.delete(id);
    setSelected(next);
  }

  function openDialog(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    setDetails(null);
    dialogRef.current?.showModal();
    void Promise.all(chosen.map((o) => dataSource.getOrder(o.id))).then(setDetails);
  }

  async function approve() {
    setApproving(true);
    try {
      const result = await dataSource.approveBatch(
        chosen.map((o) => ({ orderId: o.id, version: o.version })),
      );
      setMessage(resultMessage(result));
      setSelected(new Set());
      dialogRef.current?.close();
    } catch (error) {
      setMessage(forbiddenMessageOf(error));
      dialogRef.current?.close();
    } finally {
      setApproving(false);
    }
  }

  if (queue.count === 0) {
    return (
      <div className="reviews-page">
        <p className="reviews-page-empty">確認待ちの注文はありません</p>
        <p role="status">{message}</p>
      </div>
    );
  }

  return (
    <form className="reviews-page" onSubmit={openDialog}>
      <ReviewList
        title="途中で止まった注文"
        items={stopped.map((o) => toItem(o, now, canApprove))}
        selected={selected}
        onToggle={toggle}
      />
      <ReviewList
        title="最終承認待ち"
        items={awaiting.map((o) => toItem(o, now, canApprove))}
        selected={selected}
        onToggle={toggle}
      />
      {canApprove && (
        <div className="reviews-page-actions">
          <button type="submit" className="button button-primary" disabled={chosen.length === 0}>
            まとめて承認
          </button>
          <span className="reviews-page-hint">問題なしの最終承認待ちだけを選べます</span>
        </div>
      )}
      <p className="reviews-page-message" role="status">
        {message}
      </p>
      {canApprove && (
        <BatchApproveDialog
          ref={dialogRef}
          count={chosen.length}
          orders={details}
          approving={approving}
          onApprove={() => void approve()}
          onClose={() => dialogRef.current?.close()}
        />
      )}
    </form>
  );
}
