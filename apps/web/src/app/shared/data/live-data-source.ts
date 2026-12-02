import type { DataSource } from './data-source';

// 本物版の入口 (API と Firestore)。ステップ 6 で作る。それまでは呼ぶと throw する。

function notImplemented(): never {
  throw new Error('本物版の入口はまだ実装していない (ステップ 6)');
}

export function createLiveDataSource(): DataSource {
  return {
    getCurrentUser: notImplemented,
    subscribeOrderSummaries: notImplemented,
    subscribeStats: notImplemented,
    subscribeActivity: notImplemented,
    uploadDocument: notImplemented,
    listOrders: notImplemented,
    getOrder: notImplemented,
    approveBatch: notImplemented,
    getExportStatus: notImplemented,
    createExport: notImplemented,
    downloadExport: notImplemented,
    getOrderReview: notImplemented,
    approveOrder: notImplemented,
    rejectOrder: notImplemented,
    retryOrder: notImplemented,
    listCustomers: notImplemented,
    putCustomers: notImplemented,
    listProducts: notImplemented,
    putProducts: notImplemented,
    listInventory: notImplemented,
    createInventoryImport: notImplemented,
    applyInventoryImport: notImplemented,
    getSettings: notImplemented,
    putSettings: notImplemented,
    listUsers: notImplemented,
    inviteUser: notImplemented,
    deactivateUser: notImplemented,
  };
}
