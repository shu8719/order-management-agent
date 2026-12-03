/**
 * 手元の Firebase エミュレータ (Auth 9099・Firestore 8080) に、本物版の画面を確かめる種をまく。
 * backend が無くても、ログインと Firestore の購読 (AIオフィスが再読み込みなしに変わること) を確かめられる。
 *
 *   node scripts/emulator-seed.ts seed      利用者 (クレーム付き)・members・注文の要約・本日の数字・活動ログ
 *   node scripts/emulator-seed.ts receive   注文が 1 件届いたことにする (受付係が作業中になる)
 *   node scripts/emulator-seed.ts advance   進行中の注文を、それぞれ次の段階へ進める
 *   node scripts/emulator-seed.ts stop sato 利用者を停止する (members の active を false にする)
 *
 * エミュレータの起動 (リポジトリの根で):
 *   ./infra/firestore/node_modules/.bin/firebase emulators:start --project demo-juhacchu --only auth,firestore
 * 書き込みは、エミュレータの管理者のトークン (Bearer owner) でルールを通さずに行う。
 */

const projectId = 'demo-juhacchu';
const tenantId = 'tenant-demo';
const tenantName = 'サンプル精工株式会社';
const authUrl = 'http://127.0.0.1:9099';
const firestoreUrl = `http://127.0.0.1:8080/v1/projects/${projectId}/databases/(default)/documents`;
const owner = { Authorization: 'Bearer owner', 'Content-Type': 'application/json' };

const people = {
  sato: { email: 'sato@example.com', displayName: '佐藤 花子', role: 'approver' },
  suzuki: { email: 'suzuki@example.com', displayName: '鈴木 一郎', role: 'admin' },
  takahashi: { email: 'takahashi@example.com', displayName: '高橋 健', role: 'viewer' },
} as const;
const password = 'password123';

const stages = ['intake', 'extraction', 'matching', 'allocation', 'reply', 'done'] as const;
type Stage = (typeof stages)[number];
const agentNames: Record<Stage, string> = {
  intake: '受付係',
  extraction: '読取係',
  matching: '照合係',
  allocation: '在庫係',
  reply: '回答係',
  done: '課長',
};

type Value =
  | { stringValue: string }
  | { integerValue: string }
  | { doubleValue: number }
  | { booleanValue: boolean }
  | { nullValue: null }
  | { arrayValue: { values: Value[] } };

function toValue(value: unknown): Value {
  if (value === null || value === undefined) return { nullValue: null };
  if (typeof value === 'string') return { stringValue: value };
  if (typeof value === 'boolean') return { booleanValue: value };
  if (typeof value === 'number') {
    return Number.isInteger(value) ? { integerValue: String(value) } : { doubleValue: value };
  }
  if (Array.isArray(value)) return { arrayValue: { values: value.map(toValue) } };
  throw new Error(`扱えない値: ${String(value)}`);
}

function fromValue(value: Record<string, unknown>): unknown {
  if ('integerValue' in value) return Number(value['integerValue']);
  if ('nullValue' in value) return null;
  return Object.values(value)[0];
}

async function request(url: string, init: RequestInit = {}): Promise<unknown> {
  const response = await fetch(url, { ...init, headers: owner });
  if (!response.ok)
    throw new Error(`${init.method ?? 'GET'} ${url}: ${response.status} ${await response.text()}`);
  return response.json();
}

async function putDoc(path: string, data: Record<string, unknown>) {
  const fields = Object.fromEntries(
    Object.entries(data).map(([key, value]) => [key, toValue(value)]),
  );
  await request(`${firestoreUrl}/${path}`, { method: 'PATCH', body: JSON.stringify({ fields }) });
}

async function listDocs(path: string): Promise<{ id: string; data: Record<string, unknown> }[]> {
  const body = (await request(`${firestoreUrl}/${path}?pageSize=300`)) as {
    documents?: { name: string; fields: Record<string, Record<string, unknown>> }[];
  };
  return (body.documents ?? []).map((doc) => ({
    id: doc.name.split('/').at(-1)!,
    data: Object.fromEntries(Object.entries(doc.fields).map(([k, v]) => [k, fromValue(v)])),
  }));
}

/** 利用者を作り (あれば作り直さない)、会社と役割をカスタムクレームに入れる */
async function ensureUser(person: (typeof people)[keyof typeof people]): Promise<string> {
  const lookup = (await request(
    `${authUrl}/identitytoolkit.googleapis.com/v1/projects/${projectId}/accounts:lookup`,
    {
      method: 'POST',
      body: JSON.stringify({ email: [person.email] }),
    },
  )) as { users?: { localId: string }[] };
  const existing = lookup.users?.[0]?.localId;
  const uid =
    existing ??
    (
      (await request(
        `${authUrl}/identitytoolkit.googleapis.com/v1/projects/${projectId}/accounts`,
        {
          method: 'POST',
          body: JSON.stringify({ email: person.email, password, displayName: person.displayName }),
        },
      )) as { localId: string }
    ).localId;
  await request(
    `${authUrl}/identitytoolkit.googleapis.com/v1/projects/${projectId}/accounts:update`,
    {
      method: 'POST',
      body: JSON.stringify({
        localId: uid,
        displayName: person.displayName,
        customAttributes: JSON.stringify({ tenantId, role: person.role, tenantName }),
      }),
    },
  );
  await putDoc(`tenants/${tenantId}/members/${uid}`, { active: true, role: person.role });
  return uid;
}

function minutesAgo(minutes: number): string {
  return Temporal.Now.instant().subtract({ minutes }).toString();
}

function summary(
  receiptNo: number,
  stage: Stage,
  status: string,
  minutes: number,
  extra: Record<string, unknown> = {},
) {
  return {
    receiptNo,
    customerName: ['東山製作所', '西川商店', '北浜工業', '南町金物'][receiptNo % 4],
    receivedAt: minutesAgo(minutes),
    source: receiptNo % 3 === 0 ? 'email' : 'upload',
    lineCount: (receiptNo % 4) + 1,
    amount: null,
    stage,
    status,
    progressText: null,
    reviewReason: null,
    updatedAt: minutesAgo(Math.max(minutes - 1, 0)),
    batchApprovable: false,
    version: 1,
    ...extra,
  };
}

async function addActivity(agentId: string, orderId: string, message: string) {
  const at = Temporal.Now.instant().toString();
  await putDoc(`tenants/${tenantId}/activity/${at.replace(/[^0-9]/g, '')}-${orderId}`, {
    at,
    agentId,
    orderId,
    message,
  });
}

async function seed() {
  // Firestore の中身を一度空にしてから、種をまき直す (エミュレータだけにある API)
  await request(
    `http://127.0.0.1:8080/emulator/v1/projects/${projectId}/databases/(default)/documents`,
    {
      method: 'DELETE',
    },
  );
  for (const person of Object.values(people)) console.log(person.email, await ensureUser(person));
  const orders: [string, ReturnType<typeof summary>][] = [
    ['order-1101', summary(1101, 'extraction', 'processing', 6, { progressText: '2/3枚を読取中' })],
    [
      'order-1102',
      summary(1102, 'matching', 'needs_review', 25, { reviewReason: '1行目の品番が決まりません' }),
    ],
    [
      'order-1103',
      summary(1103, 'reply', 'awaiting_approval', 50, { batchApprovable: true, amount: 48600 }),
    ],
    ['order-1104', summary(1104, 'done', 'confirmed', 90, { amount: 12800 })],
  ];
  for (const [id, data] of orders) await putDoc(`tenants/${tenantId}/orderSummaries/${id}`, data);
  await putStats(4);
  await addActivity('intake', 'order-1101', '#1101 を受け付けました');
  console.log(`種をまきました。ログイン: ${people.sato.email} / ${password}`);
}

async function putStats(received: number) {
  await putDoc(`tenants/${tenantId}/stats/today`, {
    date: Temporal.Now.plainDateISO('Asia/Tokyo').toString(),
    received,
    receivedEmail: Math.floor(received / 3),
    receivedUpload: received - Math.floor(received / 3),
    noEditApprovalRate: 0.75,
    avgSeconds: 142,
  });
}

async function receive() {
  const summaries = await listDocs(`tenants/${tenantId}/orderSummaries`);
  const receiptNo = Math.max(1100, ...summaries.map((s) => Number(s.data['receiptNo']))) + 1;
  const id = `order-${receiptNo}`;
  await putDoc(
    `tenants/${tenantId}/orderSummaries/${id}`,
    summary(receiptNo, 'intake', 'processing', 0, { progressText: '注文書を確かめています' }),
  );
  await putStats(summaries.length + 1);
  await addActivity('intake', id, `#${receiptNo} を受け付けました`);
  console.log(`#${receiptNo} が届きました`);
}

async function advance() {
  const summaries = await listDocs(`tenants/${tenantId}/orderSummaries`);
  for (const { id, data } of summaries.filter((s) => s.data['status'] === 'processing')) {
    const next = stages[stages.indexOf(data['stage'] as Stage) + 1] ?? 'done';
    const status = next === 'done' ? 'confirmed' : 'processing';
    await putDoc(`tenants/${tenantId}/orderSummaries/${id}`, {
      ...data,
      stage: next,
      status,
      progressText: null,
      updatedAt: Temporal.Now.instant().toString(),
      version: Number(data['version']) + 1,
    });
    const message = next === 'done' ? 'を確定しました' : `を${agentNames[next]}へ渡しました`;
    await addActivity(
      next === 'done' ? 'manager' : next,
      id,
      `#${String(data['receiptNo'])} ${message}`,
    );
    console.log(`#${String(data['receiptNo'])}: ${String(data['stage'])} → ${next}`);
  }
}

async function stop(name: keyof typeof people) {
  const uid = await ensureUser(people[name]);
  await putDoc(`tenants/${tenantId}/members/${uid}`, { active: false, role: people[name].role });
  console.log(`${people[name].email} を停止しました`);
}

const [command = 'seed', arg] = process.argv.slice(2);
const commands: Record<string, () => Promise<void>> = {
  seed,
  receive,
  advance,
  stop: () => stop((arg ?? 'sato') as keyof typeof people),
};
await (commands[command] ?? (() => Promise.reject(new Error(`知らないコマンド: ${command}`))))();

// top-level await を使うので module にする
export {};
