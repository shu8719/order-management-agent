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

export function officeFixture(now: Temporal.Instant): Required<Omit<FixtureOptions, 'role'>> {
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
