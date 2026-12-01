// Firestore のセキュリティルール（設計書8.2・11章）をエミュレータで確かめる。
// 実行: pnpm exec firebase emulators:exec --only firestore "pnpm exec vitest run"
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import {
  assertFails,
  assertSucceeds,
  initializeTestEnvironment,
  type RulesTestEnvironment,
} from "@firebase/rules-unit-testing";
import {
  collection,
  deleteDoc,
  doc,
  getDoc,
  getDocs,
  onSnapshot,
  setDoc,
  updateDoc,
  type Firestore,
} from "firebase/firestore";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";

const TENANT_A = "tenant-a";
const TENANT_B = "tenant-b";

const summary = (receiptNo: number) => ({
  receiptNo,
  customerName: null,
  receivedAt: "2026-12-01T00:00:00Z",
  source: "upload",
  lineCount: 0,
  amount: null,
  stage: "intake",
  status: "queued",
  progressText: null,
  reviewReason: null,
  updatedAt: "2026-12-01T00:00:00Z",
  batchApprovable: false,
  version: 1,
});

let env: RulesTestEnvironment;

beforeAll(async () => {
  env = await initializeTestEnvironment({
    projectId: "demo-juhacchu",
    firestore: {
      rules: readFileSync(fileURLToPath(new URL("./firestore.rules", import.meta.url)), "utf8"),
    },
  });
});

afterAll(async () => {
  await env.cleanup();
});

/** サーバー（Admin SDK）の書き込みの代わりに、ルールを外して書く。 */
async function serverWrite(path: string, data: Record<string, unknown>): Promise<void> {
  await env.withSecurityRulesDisabled(async (ctx) => {
    await setDoc(doc(ctx.firestore() as unknown as Firestore, path), data);
  });
}

function dbOf(uid: string, claims: Record<string, unknown>): Firestore {
  return env.authenticatedContext(uid, claims).firestore() as unknown as Firestore;
}

beforeEach(async () => {
  await env.clearFirestore();
  await serverWrite(`tenants/${TENANT_A}/members/alice`, { active: true, role: "approver" });
  await serverWrite(`tenants/${TENANT_A}/members/dave`, { active: false, role: "viewer" });
  await serverWrite(`tenants/${TENANT_B}/members/bob`, { active: true, role: "admin" });
  await serverWrite(`tenants/${TENANT_A}/orderSummaries/o1`, summary(1));
  await serverWrite(`tenants/${TENANT_A}/activity/e1`, {
    at: "2026-12-01T00:00:00Z",
    agentId: "intake",
    orderId: "o1",
    message: "#1 を受信しました",
  });
});

describe("読み取り", () => {
  it("自社の有効な利用者は orderSummaries・activity・自分の members を読める", async () => {
    const db = dbOf("alice", { tenantId: TENANT_A, role: "approver" });
    await assertSucceeds(getDoc(doc(db, `tenants/${TENANT_A}/orderSummaries/o1`)));
    await assertSucceeds(getDocs(collection(db, `tenants/${TENANT_A}/orderSummaries`)));
    await assertSucceeds(getDocs(collection(db, `tenants/${TENANT_A}/activity`)));
    await assertSucceeds(getDoc(doc(db, `tenants/${TENANT_A}/members/alice`)));
  });

  it("他社の利用者は読めない", async () => {
    const db = dbOf("bob", { tenantId: TENANT_B, role: "admin" });
    await assertFails(getDoc(doc(db, `tenants/${TENANT_A}/orderSummaries/o1`)));
    await assertFails(getDocs(collection(db, `tenants/${TENANT_A}/orderSummaries`)));
    await assertFails(getDocs(collection(db, `tenants/${TENANT_A}/activity`)));
  });

  it("他社の tenantId をクレームに持っていても、その会社の members に文書がなければ読めない", async () => {
    // bob が会社Aのクレームを持つ（クレームの設定の誤り等）場合も、members で止まる
    const db = dbOf("bob", { tenantId: TENANT_A, role: "admin" });
    await assertFails(getDoc(doc(db, `tenants/${TENANT_A}/orderSummaries/o1`)));
  });

  it("クレームに tenantId がない利用者は読めない", async () => {
    const db = dbOf("alice", { role: "approver" });
    await assertFails(getDoc(doc(db, `tenants/${TENANT_A}/orderSummaries/o1`)));
    await assertFails(getDocs(collection(db, `tenants/${TENANT_A}/orderSummaries`)));
  });

  it("members の文書がない利用者は読めない", async () => {
    const db = dbOf("eve", { tenantId: TENANT_A, role: "approver" });
    await assertFails(getDoc(doc(db, `tenants/${TENANT_A}/orderSummaries/o1`)));
    await assertFails(getDocs(collection(db, `tenants/${TENANT_A}/orderSummaries`)));
  });

  it("ログインしていなければ読めない", async () => {
    const db = env.unauthenticatedContext().firestore() as unknown as Firestore;
    await assertFails(getDoc(doc(db, `tenants/${TENANT_A}/orderSummaries/o1`)));
  });

  it("members.active == false の利用者は読めない", async () => {
    const db = dbOf("dave", { tenantId: TENANT_A, role: "viewer" });
    await assertFails(getDoc(doc(db, `tenants/${TENANT_A}/orderSummaries/o1`)));
  });

  it("停止した利用者は、停止前のトークンでも、停止後に作られた新しい注文を読めない", async () => {
    const db = dbOf("alice", { tenantId: TENANT_A, role: "approver" });
    await assertSucceeds(getDoc(doc(db, `tenants/${TENANT_A}/orderSummaries/o1`)));

    await serverWrite(`tenants/${TENANT_A}/members/alice`, { active: false, role: "approver" });
    await serverWrite(`tenants/${TENANT_A}/orderSummaries/o2`, summary(2));

    await assertFails(getDoc(doc(db, `tenants/${TENANT_A}/orderSummaries/o2`)));
    await assertFails(getDoc(doc(db, `tenants/${TENANT_A}/orderSummaries/o1`)));
    await assertFails(getDocs(collection(db, `tenants/${TENANT_A}/orderSummaries`)));
  });
});

describe("書き込み", () => {
  it("誰も書けない（自社の有効な admin も、自分の members も）", async () => {
    const admin = dbOf("bob", { tenantId: TENANT_B, role: "admin" });
    const alice = dbOf("alice", { tenantId: TENANT_A, role: "approver" });
    const anon = env.unauthenticatedContext().firestore() as unknown as Firestore;

    await assertFails(setDoc(doc(admin, `tenants/${TENANT_B}/orderSummaries/x`), summary(9)));
    await assertFails(updateDoc(doc(alice, `tenants/${TENANT_A}/orderSummaries/o1`), { status: "confirmed" }));
    await assertFails(deleteDoc(doc(alice, `tenants/${TENANT_A}/orderSummaries/o1`)));
    await assertFails(setDoc(doc(alice, `tenants/${TENANT_A}/activity/x`), { message: "x" }));
    await assertFails(setDoc(doc(alice, `tenants/${TENANT_A}/members/alice`), { active: true, role: "admin" }));
    await assertFails(setDoc(doc(admin, `tenants/${TENANT_B}/members/eve`), { active: true, role: "admin" }));
    await assertFails(setDoc(doc(anon, `tenants/${TENANT_A}/orderSummaries/x`), summary(9)));
    await assertFails(setDoc(doc(alice, `other/x`), { a: 1 }));
  });
});

describe("購読中に停止したとき", () => {
  it("開いている onSnapshot に、停止後に足した文書が届かない（またはエラーで購読が切れる）", async () => {
    const db = dbOf("alice", { tenantId: TENANT_A, role: "approver" });
    const seen: string[] = [];
    let listenError: unknown = undefined;
    let snapshots = 0;
    const unsubscribe = onSnapshot(
      collection(db, `tenants/${TENANT_A}/orderSummaries`),
      (snap) => {
        snapshots += 1;
        for (const change of snap.docChanges()) seen.push(`${change.type}:${change.doc.id}`);
      },
      (error) => {
        listenError = error;
      },
    );
    try {
      await waitFor(() => seen.includes("added:o1"));

      await serverWrite(`tenants/${TENANT_A}/members/alice`, { active: false, role: "approver" });
      await serverWrite(`tenants/${TENANT_A}/orderSummaries/o2`, summary(2));
      await sleep(3_000);

      console.info(
        "open listener after deactivation:",
        JSON.stringify({ seen, snapshots, error: listenError ? String(listenError) : null }),
      );
      expect(seen).not.toContain("added:o2");
    } finally {
      unsubscribe();
    }
  });
});

function sleep(ms: number): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitFor(cond: () => boolean, timeoutMs = 10_000): Promise<void> {
  const start = Date.now();
  while (!cond()) {
    if (Date.now() - start > timeoutMs) throw new Error("timed out waiting for condition");
    await sleep(50);
  }
}
