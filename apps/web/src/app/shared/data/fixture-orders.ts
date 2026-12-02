import { countByTab, isInTab } from '../domain/order-tabs';
import type { OrderDetail, OrderListPage, OrderListQuery, OrderSummary } from './data-source';

// 架空データ版の注文一覧と注文の詳細。本物版ではサーバー (GET /orders、GET /orders/{id}) が行う。

/** 注文一覧の 1 ページの件数 */
export const orderPageSize = 20;

const catalog = [
  { code: 'HB-M8-30', name: '六角ボルト M8×30', unit: '本' },
  { code: 'HN-M8', name: '六角ナット M8', unit: '個' },
  { code: 'WS-8', name: '平座金 8mm', unit: '個' },
  { code: 'SB-M6-20', name: 'なべ小ねじ M6×20', unit: '本' },
  { code: 'AB-50', name: 'アングルブラケット 50', unit: '個' },
  { code: 'SP-12', name: 'スプリングピン 12mm', unit: '本' },
] as const;

/** 原本のページ画像 (public/fixtures/ に置いた架空の注文書) */
const pageImages = ['/fixtures/order-page-1.svg', '/fixtures/order-page-2.svg'];

/** 注文の詳細を、注文番号から決まった形で作る (同じ注文なら必ず同じ明細)。 */
export function fixtureDetail(summary: OrderSummary): OrderDetail {
  const lines = Array.from({ length: Math.max(summary.lineCount, 1) }, (_, index) => {
    const item = catalog[(summary.receiptNo + index) % catalog.length] ?? catalog[0];
    const quantity = (((summary.receiptNo + index * 7) % 9) + 1) * 10;
    return {
      line_no: index + 1,
      raw_name: item.name,
      raw_code: item.code,
      product_code: item.code,
      product_id: `product-${item.code}`,
      product_name: item.name,
      quantity,
      unit: item.unit,
      allocated_quantity: quantity,
      reply_date: Temporal.Instant.from(summary.receivedAt)
        .toZonedDateTimeISO('Asia/Tokyo')
        .toPlainDate()
        .add({ days: 3 + index })
        .toString(),
      confidence: {},
      candidates: [],
    };
  });
  return {
    id: summary.id,
    receipt_no: summary.receiptNo,
    order_number: `PO-${summary.receiptNo}`,
    customer: summary.customerName
      ? { id: `customer-${summary.customerName}`, name: summary.customerName }
      : null,
    requested_date: null,
    stage: summary.stage,
    status: summary.status,
    review_reasons: summary.reviewReason ? [summary.reviewReason] : [],
    reply_draft: null,
    lines,
    pages: [
      { page_no: 1, url: pageImages[summary.receiptNo % pageImages.length] ?? pageImages[0]! },
    ],
    stage_history: [],
    version: summary.version,
  };
}

function receivedDate(summary: OrderSummary): string {
  return Temporal.Instant.from(summary.receivedAt)
    .toZonedDateTimeISO('Asia/Tokyo')
    .toPlainDate()
    .toString();
}

// 注文番号 (#1042 / 1042)・取引先・品名で探す
function matchesText(summary: OrderSummary, q: string): boolean {
  const text = q.trim().replace(/^#/, '');
  if (text === '') return true;
  const names = fixtureDetail(summary).lines.map((line) => line.raw_name);
  return [String(summary.receiptNo), summary.customerName ?? '', ...names].some((value) =>
    value.includes(text),
  );
}

function inPeriod(summary: OrderSummary, from: string, to: string): boolean {
  const date = receivedDate(summary);
  return (from === '' || date >= from) && (to === '' || date <= to);
}

/** 架空データ版の注文一覧。タブごとの件数は、検索と期間で絞ったうえで数える。 */
export function queryOrders(
  summaries: readonly OrderSummary[],
  query: OrderListQuery,
): OrderListPage {
  const found = summaries.filter(
    (s) => matchesText(s, query.q) && inPeriod(s, query.from, query.to),
  );
  const direction = query.sort === 'oldest' ? 1 : -1;
  const inTab = found
    .filter((s) => isInTab(s.status, query.tab))
    .sort(
      (a, b) =>
        direction * Temporal.Instant.compare(a.receivedAt, b.receivedAt) ||
        direction * (a.receiptNo - b.receiptNo),
    );
  const start = (query.page - 1) * orderPageSize;
  return {
    items: inTab.slice(start, start + orderPageSize),
    total: inTab.length,
    page: query.page,
    pageSize: orderPageSize,
    counts: countByTab(found),
  };
}
