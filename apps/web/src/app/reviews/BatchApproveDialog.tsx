import { useId, useRef, useState, type Ref } from 'react';
import type { OrderDetail } from '../shared/data/data-source';
import './BatchApproveDialog.css';

interface BatchApproveDialogProps {
  ref: Ref<HTMLDialogElement>;
  /** まとめて承認する注文の件数 (詳細を読み込む前から見出しに出す) */
  count: number;
  /** 注文ごとの詳細。読み込む前は null */
  orders: readonly OrderDetail[] | null;
  approving: boolean;
  onApprove: () => void;
  onClose: () => void;
}

interface Preview {
  readonly receiptNo: number;
  readonly pages: OrderDetail['pages'];
}

type OrderLine = OrderDetail['lines'][number];

function quantityText({ quantity, unit }: OrderLine): string {
  return quantity === null ? '—' : `${quantity}${unit ?? ''}`;
}

// 明細の要約 1 行 (品番・品名・数量・回答納期)
function LineRow({ line }: { line: OrderLine }) {
  return (
    <tr>
      <td>{line.product_code ?? '—'}</td>
      <td>{line.product_name ?? line.raw_name}</td>
      <td className="batch-order-numeric">{quantityText(line)}</td>
      <td>{line.reply_date ?? '—'}</td>
    </tr>
  );
}

function OrderSummaryCard({
  order,
  onPreview,
}: {
  order: OrderDetail;
  onPreview: (preview: Preview) => void;
}) {
  const titleId = useId();
  const first = order.pages[0];
  return (
    <article className="batch-order" aria-labelledby={titleId}>
      <h3 id={titleId} className="batch-order-title">
        #{order.receipt_no} {order.customer?.name ?? '取引先不明'}
      </h3>
      <div className="batch-order-body">
        {first && (
          <button
            type="button"
            className="batch-order-thumbnail"
            aria-label={`#${order.receipt_no} の原本を拡大`}
            onClick={() => onPreview({ receiptNo: order.receipt_no, pages: order.pages })}
          >
            <img src={first.url} alt="" width={120} height={170} />
          </button>
        )}
        <div className="l-reel">
          <table className="data-table batch-order-lines">
            <caption className="visually-hidden">#{order.receipt_no} の明細の要約</caption>
            <thead>
              <tr>
                <th scope="col">品番</th>
                <th scope="col">品名</th>
                <th scope="col">数量</th>
                <th scope="col">回答納期</th>
              </tr>
            </thead>
            <tbody>
              {order.lines.map((line) => (
                <LineRow key={line.line_no} line={line} />
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </article>
  );
}

// 原本の拡大 (まとめて承認のダイアログの上に重ねるモーダルの <dialog>)
interface PagePreviewDialogProps {
  ref: Ref<HTMLDialogElement>;
  preview: Preview | null;
  onClose: () => void;
}

function PagePreviewDialog({ ref, preview, onClose }: PagePreviewDialogProps) {
  const titleId = useId();
  return (
    <dialog ref={ref} className="modal-dialog page-preview-dialog" aria-labelledby={titleId}>
      <div className="modal-dialog-body">
        <h3 id={titleId} className="modal-dialog-title">
          #{preview?.receiptNo} の原本
        </h3>
        <div className="page-preview-pages">
          {preview?.pages.map((page) => (
            <img
              key={page.page_no}
              src={page.url}
              alt={`#${preview.receiptNo} の原本 ${page.page_no}ページ目`}
              width={600}
              height={848}
            />
          ))}
        </div>
        <div className="modal-dialog-actions">
          <button type="button" className="button button-secondary" onClick={onClose}>
            閉じる
          </button>
        </div>
      </div>
    </dialog>
  );
}

/**
 * まとめて承認の確かめ (モーダルの <dialog>)。注文ごとに明細の要約と原本の縮小画像を並べ、
 * チェックを入れるだけの承認にしない。縮小画像を選ぶと原本を拡大する。
 */
export function BatchApproveDialog({
  ref,
  count,
  orders,
  approving,
  onApprove,
  onClose,
}: BatchApproveDialogProps) {
  const titleId = useId();
  const previewRef = useRef<HTMLDialogElement>(null);
  const [preview, setPreview] = useState<Preview | null>(null);

  function showPreview(next: Preview) {
    setPreview(next);
    previewRef.current?.showModal();
  }

  return (
    <dialog ref={ref} className="modal-dialog batch-approve-dialog" aria-labelledby={titleId}>
      <div className="modal-dialog-body">
        <h2 id={titleId} className="modal-dialog-title">
          まとめて承認（{count}件）
        </h2>
        <p className="batch-approve-note">明細と原本を確かめてから承認してください。</p>
        {orders === null ? (
          <p>読み込んでいます</p>
        ) : (
          <div className="batch-approve-orders">
            {orders.map((order) => (
              <OrderSummaryCard key={order.id} order={order} onPreview={showPreview} />
            ))}
          </div>
        )}
        <div className="modal-dialog-actions">
          <button type="button" className="button button-secondary" onClick={onClose}>
            やめる
          </button>
          <button
            type="button"
            className="button button-primary"
            disabled={orders === null || approving}
            onClick={onApprove}
          >
            {count}件を承認
          </button>
        </div>
      </div>
      <PagePreviewDialog
        ref={previewRef}
        preview={preview}
        onClose={() => previewRef.current?.close()}
      />
    </dialog>
  );
}
