import type { Role } from '../data/data-source';

/** 役割の呼び方 (ナビの利用者の欄、設定の利用者の一覧と招待) */
export const roleLabels: Record<Role, string> = {
  admin: '管理者',
  approver: '受注担当',
  viewer: '閲覧者',
};
