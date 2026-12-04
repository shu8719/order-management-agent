import { incomingOf } from '../domain/review-detail';
import { countByTab, isInTab, orderPageSize } from '../domain/order-tabs';
import type {
  Customer,
  OrderDetail,
  OrderListPage,
  OrderListQuery,
  OrderReview,
  OrderSummary,
  Product,
} from './data-source';

// 架空データ版の注文一覧・注文の詳細・確認画面の内容・品番マスタ・取引先。
// 本物版ではサーバー (GET /orders、GET /orders/{id}、GET /products、GET /customers) が行う。

/** 注文一覧の 1 ページの件数 */
export { orderPageSize };

/** 品番マスタ (架空)。照合係の候補にもここから出す */
const stockProducts: readonly Product[] = [
  ['HB-M8-30', '六角ボルト M8×30 半ねじ', '本', 18],
  ['HB-M8-30F', '六角ボルト M8×30 全ねじ', '本', 16],
  ['HN-M8', '六角ナット M8', '個', 6],
  ['WS-8', '平座金 8mm', '個', 3],
  ['SB-M6-20', 'なべ小ねじ M6×20', '本', 5],
  ['AB-50', 'アングルブラケット 50', '個', 120],
  ['SP-12', 'スプリングピン 12mm', '本', 9],
].map(([code, name, unit, price]): Product => ({
  id: `product-${String(code)}`,
  code: String(code),
  name: String(name),
  unit: String(unit),
  unit_price: Number(price),
  kind: 'stock',
  lead_time_days: null,
}));

/** 品番マスタ (架空)。受注生産品は在庫を持たず、製作日数で納期を決める */
export const fixtureProducts: readonly Product[] = [
  ...stockProducts,
  {
    id: 'product-CB-200',
    code: 'CB-200',
    name: '特注ブラケット 200',
    unit: '個',
    unit_price: 3800,
    kind: 'make_to_order',
    lead_time_days: 14,
  },
];

/** 取引先 (架空) */
export const fixtureCustomers: readonly Customer[] = [
  '東山製作所',
  '西川商店',
  '北浜工業',
  '南町金物',
  '中央機工',
].map((name, index) => ({
  id: `customer-${name}`,
  code: `C${String(index + 1).padStart(3, '0')}`,
  name,
  email: `order${index + 1}@example.com`,
  fax: null,
}));

/** 明細の行に順に使う品目 (品番が決まらない行の候補になる全ねじは除く) */
const lineProducts = stockProducts.filter((p) => p.code !== 'HB-M8-30F');

/** 原本のページ画像 (public/fixtures/ に置いた架空の注文書) */
const pageImages = ['/fixtures/order-page-1.svg', '/fixtures/order-page-2.svg'];

const reviewReasons: Partial<Record<OrderSummary['stage'], readonly string[]>> = {
  matching: [
    '1行目の品番欄が空いていたので、品名から2件に絞りました。手書きのメモ「半ねじ」と過去の注文から、1つ目をおすすめします。念のため数量も確かめてください。',
  ],
  allocation: [
    '1行目の在庫が160本足りません。入荷予定を見て、回答納期を入れてください。',
    '3行目の数量の読み取りの確信度が低めです。',
  ],
};

function tokyoDate(iso: string, days: number): string {
  return Temporal.Instant.from(iso)
    .toZonedDateTimeISO('Asia/Tokyo')
    .toPlainDate()
    .add({ days })
    .toString();
}

type Line = OrderDetail['lines'][number];

// 在庫係が明細を引き当て済みの注文か (架空の注文の在庫係の結果。差し戻した注文は仮引当を戻してある)
function allocatedOrder(summary: OrderSummary): boolean {
  if (summary.status === 'rejected') return false;
  if (summary.stage === 'allocation') return summary.status === 'needs_review';
  return summary.stage === 'reply' || summary.stage === 'done';
}

function baseLine(summary: OrderSummary, index: number): Line {
  const product =
    lineProducts[(summary.receiptNo + index) % lineProducts.length] ?? lineProducts[0]!;
  const quantity = (((summary.receiptNo + index * 7) % 9) + 1) * 10;
  return {
    line_no: index + 1,
    raw_name: product.name,
    raw_code: product.code,
    product_code: product.code,
    product_id: product.id,
    product_name: product.name,
    product_locked: false,
    quantity,
    unit: product.unit,
    allocated_quantity: quantity,
    allocation_outcome: allocatedOrder(summary) ? 'allocated' : null,
    stock: null,
    reply_date: tokyoDate(summary.receivedAt, 3 + index),
    confidence: { product: 0.96, quantity: 0.98 },
    candidates: [],
  };
}

// 照合で止まった注文の 1 行目: 品番欄が空で、品名から候補を 2 件に絞った
function unmatchedLine(line: Line): Line {
  return {
    ...line,
    raw_name: '六角ボルト M8×30',
    raw_code: null,
    product_code: null,
    product_id: null,
    product_name: null,
    product_locked: false,
    unit: '本',
    allocated_quantity: null,
    allocation_outcome: null,
    stock: null,
    reply_date: null,
    confidence: { product: 0.41, quantity: 0.97 },
    candidates: [
      {
        product_id: 'product-HB-M8-30',
        code: 'HB-M8-30',
        name: '六角ボルト M8×30 半ねじ',
        score: 0.82,
        on_hand: 1200,
        recommended: true,
      },
      {
        product_id: 'product-HB-M8-30F',
        code: 'HB-M8-30F',
        name: '六角ボルト M8×30 全ねじ',
        score: 0.64,
        on_hand: 300,
        recommended: false,
      },
    ],
  };
}

// 在庫で止まった注文: 1 行目の在庫が足りず (在庫係は引き当てない)、3 行目の数量の確信度が低い
function allocationLines(summary: OrderSummary, lines: Line[]): Line[] {
  return lines.map((line) => {
    if (line.line_no === 1)
      return {
        ...line,
        quantity: 200,
        allocated_quantity: null,
        allocation_outcome: 'short',
        reply_date: null,
        stock: {
          on_hand: 40,
          as_of: summary.receivedAt,
          provisional_others: 120,
          incoming: [
            { date: tokyoDate(summary.receivedAt, 5), quantity: 500 },
            { date: tokyoDate(summary.receivedAt, 12), quantity: 300 },
          ],
        },
      };
    if (line.line_no === 3) return { ...line, confidence: { product: 0.95, quantity: 0.66 } };
    return line;
  });
}

function stoppedLines(summary: OrderSummary, lines: Line[]): Line[] {
  if (summary.status !== 'needs_review') return lines;
  if (summary.stage === 'matching')
    return lines.map((l) => (l.line_no === 1 ? unmatchedLine(l) : l));
  return summary.stage === 'allocation' ? allocationLines(summary, lines) : lines;
}

function replyDraft(summary: OrderSummary, lines: readonly Line[]): string | null {
  if (summary.stage !== 'done') return null;
  const rows = lines.map(
    (l) =>
      `・${l.product_name ?? l.raw_name} ${l.quantity ?? ''}${l.unit ?? ''}: ${l.reply_date ?? '未定'} 出荷`,
  );
  return [
    `${summary.customerName ?? ''} 御中`,
    'ご注文ありがとうございます。下記のとおり回答いたします。',
    ...rows,
  ].join('\n');
}

function reviewReasonsOf(summary: OrderSummary): string[] {
  if (summary.status !== 'needs_review') return [];
  return [...(reviewReasons[summary.stage] ?? [summary.reviewReason ?? '確認が必要です'])];
}

/** 注文の詳細を、注文の要約から決まった形で作る (同じ注文なら必ず同じ明細)。 */
export function fixtureDetail(summary: OrderSummary): OrderDetail {
  const count = Math.max(summary.lineCount, 1);
  const lines = stoppedLines(
    summary,
    Array.from({ length: count }, (_, index) => baseLine(summary, index)),
  );
  const customer = fixtureCustomers.find((c) => c.name === summary.customerName) ?? null;
  return {
    id: summary.id,
    receipt_no: summary.receiptNo,
    received_at: summary.receivedAt,
    source: summary.source,
    header_confidence: {},
    failure_reason: null,
    order_number: `PO-${summary.receiptNo}`,
    customer,
    requested_date: tokyoDate(summary.receivedAt, 8),
    stage: summary.stage,
    status: summary.status,
    review_reasons: reviewReasonsOf(summary),
    reply_draft: replyDraft(summary, lines),
    lines,
    pages: [
      { page_no: 1, url: pageImages[summary.receiptNo % pageImages.length] ?? pageImages[0]! },
    ],
    stage_history: [],
    version: summary.version,
  };
}

/** 確認画面の内容。架空の確信度・失敗の理由と、明細の在庫から入荷予定を添える。 */
export function fixtureReview(summary: OrderSummary, detail: OrderDetail): OrderReview {
  return {
    detail,
    receivedAt: summary.receivedAt,
    headerConfidence: {
      customer: 0.97,
      orderNumber: 0.99,
      requestedDate: summary.status === 'needs_review' ? 0.74 : 0.93,
      receivedAt: 1,
    },
    incoming: incomingOf(detail),
    failureReason:
      summary.status === 'failed'
        ? '読取係が注文書を3回読み直しましたが、文字を読み取れませんでした。原本を確かめて、再実行してください。'
        : null,
  };
}

function receivedDate(summary: OrderSummary): string {
  return tokyoDate(summary.receivedAt, 0);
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
