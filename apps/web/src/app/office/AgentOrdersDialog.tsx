import { useId, type Ref } from 'react';
import { Link } from 'react-router';
import './AgentOrdersDialog.css';

export interface AgentOrderItem {
  readonly id: string;
  readonly receiptNo: number;
  readonly customerName: string;
  readonly detail: string;
}

interface AgentOrdersDialogProps {
  ref: Ref<HTMLDialogElement>;
  /** 係名 (例: 読取係) */
  agentName: string;
  orders: readonly AgentOrderItem[];
  /** 「閉じる」を押したとき。親が close() を呼ぶ */
  onClose: () => void;
}

/**
 * 机を選ぶと開く、その係が持つ注文の一覧 (モーダルの <dialog>)。開くのは親が showModal() で行う。
 * Esc とボタンで閉じ、閉じると focus は開いた机へ戻る (ネイティブの振る舞い)。
 */
export function AgentOrdersDialog({ ref, agentName, orders, onClose }: AgentOrdersDialogProps) {
  const titleId = useId();
  return (
    <dialog ref={ref} className="agent-orders-dialog" aria-labelledby={titleId}>
      <div className="agent-orders-dialog-body">
        <h2 id={titleId} className="agent-orders-dialog-title">
          {agentName}の注文
        </h2>
        {orders.length > 0 ? (
          <ul className="agent-orders-dialog-list">
            {orders.map((order) => (
              <li key={order.id}>
                <Link className="agent-orders-dialog-link" to={`/orders/${order.id}/review`}>
                  <span className="agent-orders-dialog-number">#{order.receiptNo}</span>
                  <span>{order.customerName}</span>
                  <span className="agent-orders-dialog-detail">{order.detail}</span>
                </Link>
              </li>
            ))}
          </ul>
        ) : (
          <p className="agent-orders-dialog-empty">いま持っている注文はありません</p>
        )}
        <div className="agent-orders-dialog-actions">
          <button type="button" className="button agent-orders-dialog-close" onClick={onClose}>
            閉じる
          </button>
        </div>
      </div>
    </dialog>
  );
}
