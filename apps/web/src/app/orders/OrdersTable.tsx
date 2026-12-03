import { ViewTransition } from 'react';
import { Link } from 'react-router';
import type { OrderSummary } from '../shared/data/data-source';
import { isAwaitingReview } from '../shared/domain/review-queue';
import { formatTokyoDateTime } from '../shared/time/tokyo-time';
import { orderStatusLabels } from '../shared/ui/agent-labels';
import { assigneeOf, formatYen, sourceLabels } from '../shared/ui/order-labels';
import './OrdersTable.css';

/** 一覧を取り直した結果を反映する transition に付ける種類。行はこの種類のときだけ動く */
export const orderListTransition = 'order-list';

// URL を変えただけの遷移 (まだ同じ一覧) では動かさず、新しい一覧の反映でだけ行を新しい位置へ移す
const rowTransition = { [orderListTransition]: 'order-row', default: 'none' };

interface OrdersTableProps {
  orders: readonly OrderSummary[];
}

/**
 * 注文の表。確認待ちの行を強調する。行は注文 ID ごとに <ViewTransition> で包み、
 * 並び替えと絞り込みで並びが変わると、行が新しい位置へ滑らかに移る (残る行は移り、
 * 増える行と消える行は cross-fade)。
 */
export function OrdersTable({ orders }: OrdersTableProps) {
  return (
    <div className="l-reel orders-table-scroll">
      <table className="data-table orders-table">
        <caption className="visually-hidden">注文</caption>
        <thead>
          <tr>
            <th scope="col">注文番号</th>
            <th scope="col">取引先</th>
            <th scope="col">受信日時</th>
            <th scope="col">受信方法</th>
            <th scope="col">明細数</th>
            <th scope="col">金額</th>
            <th scope="col">状態</th>
            <th scope="col">担当</th>
            <th scope="col">操作</th>
          </tr>
        </thead>
        <tbody>
          {orders.map((order) => {
            const attention = isAwaitingReview(order);
            return (
              <ViewTransition key={order.id} default={rowTransition}>
                <tr className="orders-table-row" data-attention={attention}>
                  <td className="orders-table-number">#{order.receiptNo}</td>
                  <td>{order.customerName ?? '—'}</td>
                  <td>
                    <time dateTime={order.receivedAt}>{formatTokyoDateTime(order.receivedAt)}</time>
                  </td>
                  <td>{sourceLabels[order.source]}</td>
                  <td className="orders-table-numeric">{order.lineCount}</td>
                  <td className="orders-table-numeric">{formatYen(order.amount)}</td>
                  <td>
                    <span className="order-status" data-status={order.status}>
                      {orderStatusLabels[order.status]}
                    </span>
                  </td>
                  <td>{assigneeOf(order)}</td>
                  <td>
                    <Link className="orders-table-action" to={`/orders/${order.id}/review`}>
                      {attention ? '確認する' : '開く'}
                    </Link>
                  </td>
                </tr>
              </ViewTransition>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
