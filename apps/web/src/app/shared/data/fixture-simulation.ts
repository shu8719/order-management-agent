import type { Activity, OrderSummary } from './data-source';
import type { FixtureDataSource } from './fixture-data-source';

// 架空データ版の更新の模擬。URL に ?simulate=1 を付けたときだけ動く (既定では動かさず、
// 単体テスト・E2E・スクリーンショットの結果を毎回同じにする)。1 回分の更新は純粋関数で、同じ入力から同じ結果になる。

type Stage = OrderSummary['stage'];

const stages: readonly Stage[] = [
  'intake',
  'extraction',
  'matching',
  'allocation',
  'reply',
  'done',
];

const agentNames: Record<Stage, string> = {
  intake: '受付係',
  extraction: '読取係',
  matching: '照合係',
  allocation: '在庫係',
  reply: '回答係',
  done: '課長',
};

const progressTexts: Record<Stage, string | null> = {
  intake: '注文書を1件受け取りました',
  extraction: '注文書を読取中',
  matching: '品番を照合中',
  allocation: '在庫を確認中',
  reply: '回答を作成中',
  done: null,
};

const customers = ['東山製作所', '西川商店', '北浜工業', '南町金物', '中央機工'];

/** 最終承認待ちを残しておく件数。超えたら古いものから確定にする */
const awaitingLimit = 3;
/** 確定・差し戻し・失敗の注文を残しておく件数 */
const finishedLimit = 10;

interface Change {
  readonly summary: OrderSummary;
  readonly agentId: string;
  readonly message: string;
}

function touch(summary: OrderSummary, now: Temporal.Instant, patch: Partial<OrderSummary>) {
  return { ...summary, ...patch, updatedAt: now.toString(), version: summary.version + 1 };
}

function nextStage(stage: Stage, tick: number): Stage {
  const jump = tick % 5 === 4 && stage === 'extraction' ? 2 : 1;
  return stages[stages.indexOf(stage) + jump] ?? 'done';
}

// 作業中の注文を次の段階へ進める。5 回に 1 回は、読取の注文が照合を飛ばす (段階を飛ぶ更新の例)
function advance(summary: OrderSummary, tick: number, now: Temporal.Instant): Change | null {
  if ((summary.receiptNo + tick) % 2 !== 0) return null;
  const next = nextStage(summary.stage, tick);
  const from = agentNames[summary.stage];
  if (next === 'done') {
    return {
      summary: touch(summary, now, {
        stage: 'done',
        status: 'awaiting_approval',
        progressText: null,
        batchApprovable: true,
      }),
      agentId: summary.stage,
      message: `#${summary.receiptNo} の回答を作り、課長の確認待ちにしました`,
    };
  }
  return {
    summary: touch(summary, now, { stage: next, progressText: progressTexts[next] }),
    agentId: summary.stage,
    message: `#${summary.receiptNo} を${from}が終え、${agentNames[next]}へ渡しました`,
  };
}

function step(summary: OrderSummary, tick: number, now: Temporal.Instant): Change | null {
  if (summary.status === 'queued') {
    return {
      summary: touch(summary, now, {
        status: 'processing',
        progressText: progressTexts[summary.stage],
      }),
      agentId: summary.stage,
      message: `#${summary.receiptNo} に${agentNames[summary.stage]}が取りかかりました`,
    };
  }
  if (summary.status === 'processing' && summary.stage !== 'done')
    return advance(summary, tick, now);
  return null;
}

// 最終承認待ちが多すぎたら、いちばん古いものを確定にする (人が承認した、とみなす)
function confirmOldest(summaries: OrderSummary[], now: Temporal.Instant): Change[] {
  const awaiting = summaries
    .filter((s) => s.status === 'awaiting_approval')
    .sort((a, b) => Temporal.Instant.compare(a.updatedAt, b.updatedAt));
  return awaiting.slice(0, Math.max(awaiting.length - awaitingLimit, 0)).map((summary) => ({
    summary: touch(summary, now, { status: 'confirmed' }),
    agentId: 'manager',
    message: `#${summary.receiptNo} を確定しました`,
  }));
}

function arrival(summaries: readonly OrderSummary[], now: Temporal.Instant): Change {
  const receiptNo = Math.max(1000, ...summaries.map((s) => s.receiptNo)) + 1;
  const summary: OrderSummary = {
    id: `sim-${receiptNo}`,
    receiptNo,
    customerName: customers[receiptNo % customers.length] ?? null,
    receivedAt: now.toString(),
    source: receiptNo % 3 === 0 ? 'email' : 'upload',
    lineCount: (receiptNo % 4) + 1,
    amount: null,
    stage: 'intake',
    status: 'processing',
    progressText: progressTexts.intake,
    reviewReason: null,
    updatedAt: now.toString(),
    batchApprovable: false,
    version: 1,
  };
  return { summary, agentId: 'intake', message: `#${receiptNo} の注文書を受け取りました` };
}

function prune(summaries: OrderSummary[]): OrderSummary[] {
  const finished = new Set(['confirmed', 'rejected', 'failed']);
  const old = summaries
    .filter((s) => finished.has(s.status))
    .sort((a, b) => b.receiptNo - a.receiptNo)
    .slice(finishedLimit)
    .map((s) => s.id);
  return summaries.filter((s) => !old.includes(s.id));
}

/** 更新の模擬 1 回分。tick は何回目の更新か (0 から)。活動ログは新しい順。 */
export function simulateTick(
  summaries: readonly OrderSummary[],
  tick: number,
  now: Temporal.Instant,
): { summaries: OrderSummary[]; activity: Activity[] } {
  const changes = [...summaries]
    .sort((a, b) => a.receiptNo - b.receiptNo)
    .flatMap((summary) => step(summary, tick, now) ?? []);
  const changedById = new Map(changes.map((c) => [c.summary.id, c.summary]));
  let next = summaries.map((s) => changedById.get(s.id) ?? s);
  const confirmed = confirmOldest(next, now);
  const confirmedById = new Map(confirmed.map((c) => [c.summary.id, c.summary]));
  next = next.map((s) => confirmedById.get(s.id) ?? s);
  const arrivals = tick % 3 === 0 ? [arrival(next, now)] : [];
  next = prune([...next, ...arrivals.map((c) => c.summary)]);
  const all = [...changes, ...confirmed, ...arrivals];
  return {
    summaries: next,
    activity: all
      .map((change, index) => ({
        id: `sim-${tick}-${index}`,
        at: now.toString(),
        agentId: change.agentId,
        orderId: change.summary.id,
        message: change.message,
      }))
      .reverse(),
  };
}

/** 一定の間隔で更新の模擬を続ける。止める関数を返す。 */
export function startFixtureSimulation(dataSource: FixtureDataSource, intervalMs = 4000) {
  let tick = 0;
  const id = setInterval(() => {
    const result = simulateTick(dataSource.getOrderSummaries(), tick, Temporal.Now.instant());
    tick += 1;
    dataSource.setOrderSummaries(result.summaries);
    [...result.activity].reverse().forEach((entry) => dataSource.addActivity(entry));
  }, intervalMs);
  return () => clearInterval(id);
}
