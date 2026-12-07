import { Link } from 'react-router';
import './SidePanel.css';

export interface ReviewQueueItem {
  readonly id: string;
  readonly receiptNo: number;
  readonly customerName: string;
  readonly reason: string;
  readonly wait: string;
  /** 待ちが長い (強調する) */
  readonly late: boolean;
}

interface ReviewQueuePanelProps {
  /** 待ち時間の長い順 */
  items: readonly ReviewQueueItem[];
  /** 確認待ちの全件数 (見出しに出す) */
  count: number;
  /** 出しきれなかった件数 */
  hidden: number;
}

const reviewPath = (id: string) => `/orders/${id}/review`;

export function ReviewQueuePanel({ items, count, hidden }: ReviewQueuePanelProps) {
  const first = items[0];
  return (
    <section className="side-panel review-queue-panel" aria-labelledby="review-queue-title">
      <h2 id="review-queue-title" className="side-panel-title">
        確認待ち {count}件
      </h2>
      {first ? (
        <>
          {/* eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- スクロールする一覧は、キーボードで届くよう tabindex=0 が要る (axe: scrollable-region-focusable) */}
          <ul className="review-queue-list" aria-label="確認待ちの一覧" tabIndex={0}>
            {items.map((item) => (
              <li key={item.id} className="review-queue-item">
                <Link className="review-queue-number" to={reviewPath(item.id)}>
                  #{item.receiptNo}
                </Link>
                <span className="review-queue-customer">{item.customerName}</span>
                <span className="review-queue-reason">{item.reason}</span>
                <span className="review-queue-wait" data-late={item.late}>
                  {item.wait}
                </span>
              </li>
            ))}
          </ul>
          {hidden > 0 && <p className="side-panel-note">ほか{hidden}件</p>}
          <Link className="button button-primary side-panel-action" to={reviewPath(first.id)}>
            確認を始める
          </Link>
        </>
      ) : (
        <p className="side-panel-empty">確認待ちの注文はありません</p>
      )}
    </section>
  );
}
