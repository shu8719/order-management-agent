import { ForbiddenError, UnavailableFeatureError } from '../data/data-source';

/** 役割が足りず、操作を断られた (403) ときの文 (ui-spec 2 章) */
export const forbiddenMessage = 'この操作の権限がありません';

/** サーバーにまだ無い機能 (501) を使おうとしたときの文 (ui-spec 2 章) */
export const unavailableMessage = 'この機能はまだ使えません';

/**
 * 断られた操作の文。役割が足りない (ForbiddenError) か、まだ無い機能 (UnavailableFeatureError) なら
 * その文を返す。ほかの失敗は投げ直す
 */
export function forbiddenMessageOf(error: unknown): string {
  if (error instanceof ForbiddenError) return forbiddenMessage;
  if (error instanceof UnavailableFeatureError) return unavailableMessage;
  throw error;
}
