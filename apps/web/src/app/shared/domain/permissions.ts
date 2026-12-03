import type { Role } from '../data/data-source';

/** 役割ごとに出す操作 (docs/spec/ui-spec.md 1 章)。出さない操作は、画面に置かない。 */
export interface Permissions {
  /** 品番マスタの編集 (CSV の一括登録) */
  readonly editMaster: boolean;
  readonly importInventory: boolean;
  /** 確認の基準・CSV の設定・取引先の変更 */
  readonly editSettings: boolean;
  /** 利用者の招待と停止 */
  readonly manageUsers: boolean;
  /** 承認・差し戻し・修正・再実行・まとめて承認 */
  readonly approveOrders: boolean;
  readonly uploadDocuments: boolean;
  readonly exportCsv: boolean;
}

const orderOperations = { approveOrders: true, uploadDocuments: true, exportCsv: true };
const adminOperations = {
  editMaster: true,
  importInventory: true,
  editSettings: true,
  manageUsers: true,
};
const none: Permissions = {
  editMaster: false,
  importInventory: false,
  editSettings: false,
  manageUsers: false,
  approveOrders: false,
  uploadDocuments: false,
  exportCsv: false,
};

const byRole: Record<Role, Permissions> = {
  admin: { ...none, ...orderOperations, ...adminOperations },
  approver: { ...none, ...orderOperations },
  viewer: none,
};

/** admin はすべて、approver は注文の操作だけ、viewer は見るだけ。 */
export function permissionsOf(role: Role): Permissions {
  return byRole[role];
}
