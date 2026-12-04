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

export type CustomerRef = components['schemas']['CustomerRef'];

/** 取引先 (GET /customers)。名前のほか、メールと FAX の宛先を持つ */
export type Customer = components['schemas']['CustomerOut'];

/** 登録する取引先 (PUT /customers)。ID は持たず、サーバーがコードで入れるか更新する */
export type CustomerInput = components['schemas']['CustomerIn'];

export type TenantSettings = components['schemas']['TenantSettings'];

export type User = components['schemas']['UserOut'];

export type InviteInput = components['schemas']['InviteRequest'];

export type InventoryImportDraft = components['schemas']['InventoryImportDraft'];

export type ApplyImportRequest = components['schemas']['ApplyImportRequest'];

/**
 * 品番マスタ・在庫の一覧の 1 行。在庫の行が無い品目 (受注生産品など) は、在庫数・時点・仮引当数を null にする。
 */
export interface InventoryRow {
  readonly product: components['schemas']['ProductOut'];
  readonly onHand: number | null;
  /** 在庫数の時点 (東京の日付、YYYY-MM-DD) */
  readonly asOf: string | null;
  /** 有効な仮引当の合計 */
  readonly provisional: number | null;
  /** 今日以降の入荷予定 (日付の順) */
  readonly incoming: readonly { readonly date: string; readonly quantity: number }[];
}

/** 最後の有効な管理者を停止しようとして断られたとき (409 last_admin) に投げる。 */
export class LastAdminError extends Error {
  constructor() {
    super('last admin');
    this.name = 'LastAdminError';
  }
}

export type Product = components['schemas']['ProductOut'];

/** 登録する品番 (PUT /products)。ID は持たず、サーバーが品番 (code) で入れるか更新する */
export type ProductInput = components['schemas']['ProductIn'];

/** 在庫数の手直し (PUT /inventory)。時点を送らなければ今 */
export type InventoryEdit = components['schemas']['InventoryEdit'];

/** 明細の品目の、入荷予定とほかの注文の仮引当 (OrderLineOut.stock)。画面は在庫が足りない明細で出す */
export interface IncomingStock {
  readonly arrivals: readonly { readonly date: string; readonly quantity: number }[];
  /** その品目の、ほかの注文の仮引当の合計 */
  readonly provisional: number;
}

export type HeaderField = 'customer' | 'orderNumber' | 'requestedDate' | 'receivedAt';

/**
 * 注文の確認画面が読む内容。contract の OrderDetail と、そこから画面のために引き出した値
 * (取引先と受信日時の確信度は contract にまだ無く、架空データ版だけが持つ)。
 */
export interface OrderReview {
  readonly detail: OrderDetail;
  /** 受信日時 (OrderDetail.received_at)。分からなければ null */
  readonly receivedAt: string | null;
  /** 取引先・注文番号・希望納期・受信日時の確信度 (0〜1) */
  readonly headerConfidence: Readonly<Partial<Record<HeaderField, number>>>;
  /** 明細の入荷予定とほかの注文の仮引当 (行番号ごと。在庫の行がある品目の明細だけ) */
  readonly incoming: Readonly<Record<number, IncomingStock>>;
  /** 失敗の理由 (failed の注文) */
  readonly failureReason: string | null;
}

export interface ApproveInput {
  /** 画面に表示していた版番号 */
  readonly version: number;
  /**
   * 直した明細。送らない項目は「直さない」。null を送れるのは reply_date (回答納期を消す) だけで、
   * ほかの項目の null はサーバーが断る (422)
   */
  readonly lineEdits: readonly components['schemas']['LineEdit'][];
  readonly headerEdit: components['schemas']['HeaderEdit'] | null;
}

export type ApproveResult = components['schemas']['ApproveResponse'];

/** 版番号が今の値と違い、操作を断られたときに投げる (ほかの担当者が先に更新した)。 */
export class VersionConflictError extends Error {
  constructor() {
    super('version conflict');
    this.name = 'VersionConflictError';
  }
}

/** まだ出力していない確定の注文が無く、CSV を出力できなかったとき (409 nothing_to_export) に投げる。 */
export class NothingToExportError extends Error {
  constructor() {
    super('nothing to export');
    this.name = 'NothingToExportError';
  }
}

/** 招待を断られたとき。conflict は登録済みのメールアドレス、upstream_failure は招待のメールを送れなかった */
export class InviteError extends Error {
  readonly code: 'conflict' | 'upstream_failure';

  constructor(code: 'conflict' | 'upstream_failure') {
    super(`invite failed: ${code}`);
    this.name = 'InviteError';
    this.code = code;
  }
}

/** 注文がもうその操作をできる状態にないとき (409 invalid_state。例: ほかの担当者が先に再実行した) に投げる。 */
export class OrderStateError extends Error {
  constructor() {
    super('invalid state');
    this.name = 'OrderStateError';
  }
}

/** 承認に付けた修正をサーバーが受け付けなかったとき (422) に投げる。 */
export class InvalidEditError extends Error {
  constructor() {
    super('invalid edit');
    this.name = 'InvalidEditError';
  }
}

/**
 * 役割が足りず、操作を断られたとき (403) に投げる。ログアウトはしない。
 * 画面は「この操作の権限がありません」と出す。
 */
export class ForbiddenError extends Error {
  constructor() {
    super('forbidden');
    this.name = 'ForbiddenError';
  }
}

/** 登録の 1 行の誤り。index は送った一覧の位置 (0 始まり)、field は項目の名前。分からなければ null */
export interface RowFieldError {
  readonly index: number | null;
  readonly field: string | null;
  /** 誤りの種類 (value_error・missing など)。画面の文はこれと項目から作る (サーバーの文は出さない) */
  readonly type: string;
}

/** 品番マスタ・取引先・在庫数の登録を、行の誤りで断られたとき (422 RowErrorsOut) に投げる。何も登録されない */
export class InvalidRowsError extends Error {
  readonly rows: readonly RowFieldError[];

  constructor(rows: readonly RowFieldError[]) {
    super('invalid rows');
    this.name = 'InvalidRowsError';
    this.rows = rows;
  }
}

/** 在庫表のファイル全体を断る理由 (400 ImportRejectedResponse.code) */
export type ImportRejectCode = components['schemas']['ImportRejectedResponse']['code'];

/** 在庫表のファイルをサーバーが断ったとき (400 ImportRejectedResponse) に投げる。 */
export class ImportRejectedError extends Error {
  readonly code: ImportRejectCode;

  constructor(code: ImportRejectCode) {
    super(`import rejected: ${code}`);
    this.name = 'ImportRejectedError';
    this.code = code;
  }
}

/**
 * 取り込みの下書きの反映・取り消しが 409 で断られたとき (ConflictResponse.code) に投げる。
 * version_conflict は、ほかの人が先に下書きを変えた。invalid_state は、もう反映済みか取り消し済み
 */
export class ImportConflictError extends Error {
  readonly code: 'version_conflict' | 'invalid_state';

  constructor(code: 'version_conflict' | 'invalid_state') {
    super(`import conflict: ${code}`);
    this.name = 'ImportConflictError';
    this.code = code;
  }
}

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
  /** まだ出力していない確定の注文を CSV に出力する。無ければ NothingToExportError */
  createExport(): Promise<ExportRecord>;
  /** 過去の出力の CSV を取り直す (何度でも同じ内容) */
  downloadExport(id: string): Promise<Blob>;
  /** 注文の確認画面の内容 */
  getOrderReview(id: string): Promise<OrderReview>;
  /**
   * 承認する (承認して再開・承認・修正して承認・修正して再計算)。版番号が違えば VersionConflictError、
   * 状態が変わっていれば OrderStateError、修正を受け付けなければ InvalidEditError
   */
  approveOrder(id: string, input: ApproveInput): Promise<ApproveResult>;
  /** 差し戻す。版番号が違えば VersionConflictError */
  rejectOrder(
    id: string,
    input: { readonly reason: string; readonly version: number },
  ): Promise<OrderDetail>;
  /** 失敗した段階を再実行する。もう failed でなければ OrderStateError */
  retryOrder(id: string): Promise<OrderDetail>;
  listCustomers(): Promise<readonly Customer[]>;
  /**
   * 取引先を登録する。コードで入れるか更新し、送らなかった取引先は消さない。返すのは登録後の全件。
   * 行の誤りは InvalidRowsError
   */
  putCustomers(customers: readonly CustomerInput[]): Promise<readonly Customer[]>;
  listProducts(): Promise<readonly Product[]>;
  /**
   * 品番マスタを登録する。品番 (code) で入れるか更新し、送らなかった品番は消さない。返すのは登録後の全件。
   * 行の誤りは InvalidRowsError
   */
  putProducts(products: readonly ProductInput[]): Promise<readonly Product[]>;
  /** 品番マスタ・在庫の一覧。品番・品名で探す (空なら全部) */
  listInventory(q: string): Promise<readonly InventoryRow[]>;
  /** 在庫数を直す (admin)。行の誤り (負の数・マスタにない品目) は InvalidRowsError */
  putInventory(edits: readonly InventoryEdit[]): Promise<void>;
  /** 在庫表のファイルから、差分の下書きを作る。反映するまで在庫も仮引当も変えない。断られたら ImportRejectedError */
  createInventoryImport(file: File): Promise<InventoryImportDraft>;
  /** 差分の下書きを反映する (在庫数を置き換え、選んだ CSV 出力の分だけ仮引当を片付ける)。409 は ImportConflictError、行の誤りは InvalidRowsError */
  applyInventoryImport(id: string, request: ApplyImportRequest): Promise<InventoryImportDraft>;
  /** 差分の下書きを取り消す (在庫も仮引当も変えない)。下書きの版番号が違えば ImportConflictError */
  discardInventoryImport(id: string, version: number): Promise<InventoryImportDraft>;
  getSettings(): Promise<TenantSettings>;
  putSettings(settings: TenantSettings): Promise<TenantSettings>;
  /** 利用者の一覧 */
  listUsers(): Promise<readonly User[]>;
  /** 招待する。登録済みのメールアドレスか、招待のメールを送れなければ InviteError */
  inviteUser(input: InviteInput): Promise<User>;
  /** 利用者を停止する。最後の有効な管理者なら LastAdminError */
  deactivateUser(uid: string): Promise<User>;
}
