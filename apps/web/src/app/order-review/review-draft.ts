import type { OrderDetail } from '../shared/data/data-source';
import type { OrderDraft } from '../shared/domain/order-edit';

/** 注文の詳細から、確認画面で直す内容の初めの値を作る。 */
export function draftOf(detail: OrderDetail): OrderDraft {
  return {
    header: {
      customerId: detail.customer?.id ?? null,
      orderNumber: detail.order_number,
      requestedDate: detail.requested_date,
    },
    lines: detail.lines.map((line) => ({
      lineNo: line.line_no,
      productId: line.product_id,
      productCode: line.product_code,
      productLocked: line.product_locked,
      quantity: line.quantity,
      unit: line.unit,
      rawName: line.raw_name,
      replyDate: line.reply_date,
    })),
  };
}
