import { permissionsOf } from './permissions';

describe('permissionsOf (役割による操作の出し分け)', () => {
  it('admin は品番マスタの編集・在庫の取り込み・設定の変更・利用者の招待と停止ができる', () => {
    expect(permissionsOf('admin')).toEqual({
      editMaster: true,
      importInventory: true,
      editSettings: true,
      manageUsers: true,
      approveOrders: true,
      uploadDocuments: true,
      exportCsv: true,
    });
  });

  it('approver は注文の承認・アップロード・CSV 出力だけができ、マスタと設定は見るだけ', () => {
    expect(permissionsOf('approver')).toEqual({
      editMaster: false,
      importInventory: false,
      editSettings: false,
      manageUsers: false,
      approveOrders: true,
      uploadDocuments: true,
      exportCsv: true,
    });
  });

  it('viewer は見るだけ', () => {
    expect(Object.values(permissionsOf('viewer')).every((allowed) => !allowed)).toBe(true);
  });
});
