import type { components } from '../contract/api';
import type { ActivityDoc, MemberDoc, OrderSummaryDoc, StatsDoc } from '../contract/firestore';

// 画面が読むデータの形は、contract/ から生成した型から作る (生成型は手で編集しない)。

export type Role = MemberDoc['role'];

export const roles: readonly Role[] = ['admin', 'approver', 'viewer'];

/** ログイン中の利用者 (docs/prd.md 「CurrentUser」)。 */
export interface CurrentUser {
  readonly uid: string;
  readonly displayName: string;
  readonly role: Role;
  readonly tenantName: string;
}

/** 注文の要約。Firestore の文書 ID を id に持つ (docs/prd.md 「OrderSummary」)。 */
export type OrderSummary = OrderSummaryDoc & { readonly id: string };

export type Stats = StatsDoc;

/** 活動ログの 1 件。Firestore の文書 ID を id に持つ。 */
export type Activity = ActivityDoc & { readonly id: string };

export type DocumentUploadResponse = components['schemas']['DocumentUploadResponse'];

export type Unsubscribe = () => void;

/**
 * 画面がデータを読む唯一の入口。架空データ版 (fixture-data-source.ts) と
 * 本物版 (live-data-source.ts) が同じ形で実装する。
 * 購読は、登録したらすぐに今の値を 1 回渡し、そのあと変わるたびに渡す。
 */
export interface DataSource {
  getCurrentUser(): CurrentUser;
  subscribeOrderSummaries(listener: (summaries: readonly OrderSummary[]) => void): Unsubscribe;
  /** 本日の数字。まだ集計が無いときは null を渡す。 */
  subscribeStats(listener: (stats: Stats | null) => void): Unsubscribe;
  /** 活動ログを新しい順に渡す。 */
  subscribeActivity(listener: (activity: readonly Activity[]) => void): Unsubscribe;
  uploadDocument(file: File): Promise<DocumentUploadResponse>;
}
