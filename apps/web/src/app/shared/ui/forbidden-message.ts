import { ForbiddenError } from '../data/data-source';

/** 役割が足りず、操作を断られた (403) ときの文 (ui-spec 2 章) */
export const forbiddenMessage = 'この操作の権限がありません';

/** 役割が足りず断られた (ForbiddenError) なら、その文を返す。ほかの失敗は投げ直す */
export function forbiddenMessageOf(error: unknown): string {
  if (error instanceof ForbiddenError) return forbiddenMessage;
  throw error;
}
