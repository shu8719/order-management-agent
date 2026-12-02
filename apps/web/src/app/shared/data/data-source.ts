import type { components } from '../contract/api';
import type { ActivityDoc, MemberDoc, OrderSummaryDoc, StatsDoc } from '../contract/firestore';
import type { OrderTab } from '../domain/order-tabs';
import type { UploadRejectCode } from '../domain/upload';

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

export type OrderSort = 'newest' | 'oldest';

/** 注文一覧の問い合わせ。期間は受信日 (東京の日付、YYYY-MM-DD、両端を含む)。空文字は指定なし */
export interface OrderListQuery {
  readonly tab: OrderTab;
  readonly q: string;
  readonly from: string;
  readonly to: string;
  readonly sort: OrderSort;
  readonly page: number;
}

export interface OrderListPage {
  readonly items: readonly OrderSummary[];
  /** 絞り込んだ注文の総数 (ページ送りに使う) */
  readonly total: number;
  readonly page: number;
  readonly pageSize: number;
  /** 検索と期間で絞ったうえでの、タブごとの件数 */
  readonly counts: Readonly<Record<OrderTab, number>>;
}

export type OrderDetail = components['schemas']['OrderDetail'];

export type ExportRecord = components['schemas']['ExportOut'];

export interface ExportStatus {
  /** まだ出力していない確定の注文の件数 (CSVを出力（確定 {N}件）の N) */
  readonly pending: number;
  /** 過去の出力。新しい順 */
  readonly exports: readonly ExportRecord[];
}

export interface BatchApproveItem {
  readonly orderId: string;
  /** 画面に表示していた版番号 */
  readonly version: number;
}

export type BatchApproveResult = components['schemas']['BatchApproveResponse'];

/** サーバーがアップロードを断ったとき (400 UploadErrorResponse) に投げる。 */
export class UploadRejectedError extends Error {
  readonly code: UploadRejectCode;

  constructor(code: UploadRejectCode) {
    super(`upload rejected: ${code}`);
    this.name = 'UploadRejectedError';
    this.code = code;
  }
}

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
  /** 注文書を送る。サーバーが断ったら UploadRejectedError を投げる */
  uploadDocument(file: File): Promise<DocumentUploadResponse>;
  /** 注文一覧 (ページ送り・検索・期間・絞り込み) */
  listOrders(query: OrderListQuery): Promise<OrderListPage>;
  /** 注文の詳細 (明細・原本のページ画像など) */
  getOrder(id: string): Promise<OrderDetail>;
  /** 問題なしの最終承認待ちをまとめて承認する。版番号が違うものなどは skipped に入る */
  approveBatch(items: readonly BatchApproveItem[]): Promise<BatchApproveResult>;
  getExportStatus(): Promise<ExportStatus>;
  /** まだ出力していない確定の注文を CSV に出力する */
  createExport(): Promise<ExportRecord>;
  /** 過去の出力の CSV を取り直す (何度でも同じ内容) */
  downloadExport(id: string): Promise<Blob>;
}
