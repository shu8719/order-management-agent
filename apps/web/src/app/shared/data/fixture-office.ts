import type { Activity, OrderSummary, Stats } from './data-source';
import type { FixtureOptions } from './fixture-data-source';

// 架空データ版で画面を開いたときのオフィス。時刻は開いた時刻 (now) からの相対で作り、
// 待ち時間や「直近 10 分」の表示が開くたびに同じになるようにする。
// 受付係・読取係は作業中、照合係は確認待ち、在庫係は完了、回答係は作業中、課長の箱に 2 件。

function minutesAgo(now: Temporal.Instant, minutes: number): string {
  return now.subtract({ minutes }).toString();
}

function order(
  now: Temporal.Instant,
  receiptNo: number,
  minutes: number,
  patch: Partial<OrderSummary>,
): OrderSummary {
  return {
    id: `fixture-order-${receiptNo}`,
    receiptNo,
    customerName: '東山製作所',
    receivedAt: minutesAgo(now, minutes + 5),
    source: 'upload',
    lineCount: 3,
    amount: null,
    stage: 'intake',
    status: 'processing',
    progressText: null,
    reviewReason: null,
    updatedAt: minutesAgo(now, minutes),
    batchApprovable: false,
    version: 3,
    ...patch,
  };
}

// 前日までの注文 (確定・差し戻し・失敗)。注文一覧のページ送りと絞り込みを確かめられるようにする
const historyCustomers = ['東山製作所', '西川商店', '北浜工業', '南町金物', '中央機工'];

function historyStatus(index: number): 'confirmed' | 'rejected' | 'failed' {
  if (index % 9 === 4) return 'rejected';
  return index % 11 === 7 ? 'failed' : 'confirmed';
}

// 終わった注文の、状態から決まる属性 (金額は確定だけ、失敗は読取で止まった)
function finishedBy(status: ReturnType<typeof historyStatus>, index: number) {
  return {
    status,
    amount: status === 'confirmed' ? 12000 + index * 3150 : null,
    stage: status === 'failed' ? ('extraction' as const) : ('done' as const),
  };
}

function history(now: Temporal.Instant): OrderSummary[] {
  return Array.from({ length: 26 }, (_, index) => {
    const receiptNo = 1036 - index;
    const at = now.subtract({ hours: 20 + index * 7 });
    return {
      id: `fixture-order-${receiptNo}`,
      receiptNo,
      customerName: historyCustomers[index % historyCustomers.length] ?? null,
      receivedAt: at.toString(),
      source: index % 3 === 0 ? 'email' : 'upload',
      lineCount: (index % 4) + 1,
      ...finishedBy(historyStatus(index), index),
      progressText: null,
      reviewReason: null,
      updatedAt: at.add({ minutes: 30 }).toString(),
      batchApprovable: false,
      version: 5,
    } satisfies OrderSummary;
  });
}

export function officeFixture(
  now: Temporal.Instant,
): Required<Pick<FixtureOptions, 'orderSummaries' | 'stats' | 'activity'>> {
  const orderSummaries: OrderSummary[] = [
    order(now, 1045, 1, {
      customerName: '北浜工業',
      progressText: '注文書を1件受け取りました',
      source: 'email',
    }),
    order(now, 1043, 2, {
      customerName: '南町金物',
      stage: 'extraction',
      progressText: '2/3枚を読取中',
    }),
    order(now, 1044, 1, { customerName: '中央機工', stage: 'extraction', status: 'queued' }),
    order(now, 1042, 12, {
      customerName: '東山製作所',
      stage: 'matching',
      status: 'needs_review',
      reviewReason: '「六角ボルト M8」の品番の候補が2件',
    }),
    order(now, 1040, 6, {
      customerName: '西川商店',
      stage: 'allocation',
      status: 'needs_review',
      reviewReason: '1行目の在庫が足りません',
      amount: 64800,
    }),
    order(now, 1041, 3, {
      customerName: '西川商店',
      stage: 'reply',
      progressText: '回答を作成中',
      amount: 48600,
    }),
    order(now, 1039, 20, {
      customerName: '北浜工業',
      stage: 'done',
      status: 'awaiting_approval',
      amount: 125000,
      batchApprovable: true,
    }),
    order(now, 1038, 26, {
      customerName: '中央機工',
      stage: 'done',
      status: 'awaiting_approval',
      amount: 32400,
      batchApprovable: true,
    }),
    order(now, 1037, 40, {
      customerName: '南町金物',
      stage: 'done',
      status: 'confirmed',
      amount: 9800,
    }),
    ...history(now),
  ];
  const stats: Stats = {
    date: now.toZonedDateTimeISO('Asia/Tokyo').toPlainDate().toString(),
    received: 12,
    receivedUpload: 9,
    receivedEmail: 3,
    noEditApprovalRate: 0.83,
    avgSeconds: 200,
  };
  const activity: Activity[] = [
    {
      id: 'fixture-activity-6',
      at: minutesAgo(now, 1),
      agentId: 'intake',
      orderId: 'fixture-order-1045',
      message: '#1045 の注文書を受け取りました',
    },
    {
      id: 'fixture-activity-5',
      at: minutesAgo(now, 2),
      agentId: 'extraction',
      orderId: 'fixture-order-1043',
      message: '#1043 の読取を始めました',
    },
    {
      id: 'fixture-activity-4',
      at: minutesAgo(now, 3),
      agentId: 'allocation',
      orderId: 'fixture-order-1041',
      message: '#1041 の在庫を確保し、回答係へ渡しました',
    },
    {
      id: 'fixture-activity-3',
      at: minutesAgo(now, 12),
      agentId: 'matching',
      orderId: 'fixture-order-1042',
      message: '#1042 の品番の候補が2件で、確認をお願いしました',
    },
    {
      id: 'fixture-activity-2',
      at: minutesAgo(now, 20),
      agentId: 'reply',
      orderId: 'fixture-order-1039',
      message: '#1039 の回答を作り、課長の確認待ちにしました',
    },
    {
      id: 'fixture-activity-1',
      at: minutesAgo(now, 40),
      agentId: 'manager',
      orderId: 'fixture-order-1037',
      message: '#1037 を確定しました',
    },
  ];
  return { orderSummaries, stats, activity };
}
