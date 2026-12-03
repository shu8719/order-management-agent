import { useId } from 'react';
import { Link } from 'react-router';
import './ReviewList.css';

export interface ReviewItem {
  readonly id: string;
  readonly receiptNo: number;
  readonly customerName: string;
  readonly reason: string;
  readonly wait: string;
  /** まとめて承認に選べる (問題なし、かつ承認できる役割) */
  readonly selectable: boolean;
}

interface ReviewListProps {
  title: string;
  /** 待ち時間の長い順 */
  items: readonly ReviewItem[];
  selected: ReadonlySet<string>;
  onToggle: (id: string, checked: boolean) => void;
}

/** 確認待ちの一覧の 1 区分 (途中で止まった注文 / 最終承認待ち)。行を選ぶと確認画面へ移る。 */
export function ReviewList({ title, items, selected, onToggle }: ReviewListProps) {
  const titleId = useId();
  return (
    <section className="review-list" aria-labelledby={titleId}>
      <div className="review-list-head">
        <h2 id={titleId} className="review-list-title">
          {title}
        </h2>
        <span className="review-list-count">{items.length}件</span>
      </div>
      {items.length > 0 ? (
        <ul className="review-list-items">
          {items.map((item) => (
            <li key={item.id} className="review-list-item">
              <span className="review-list-select">
                {item.selectable && (
                  <input
                    type="checkbox"
                    aria-label={`#${item.receiptNo} をまとめて承認に入れる`}
                    checked={selected.has(item.id)}
                    onChange={(event) => onToggle(item.id, event.currentTarget.checked)}
                  />
                )}
              </span>
              <Link className="review-list-link" to={`/orders/${item.id}/review`}>
                <span className="review-list-number">#{item.receiptNo}</span>
                <span className="review-list-customer">{item.customerName}</span>
                <span className="review-list-reason">{item.reason}</span>
              </Link>
              <span className="review-list-wait">{item.wait}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="review-list-empty">この区分の注文はありません</p>
      )}
    </section>
  );
}
