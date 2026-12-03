import type { SignInErrorCode } from '../shared/live/session';

/** ログインできなかった理由の文 (docs/spec/ui-spec.md 2 章) */
export const signInMessages: Record<SignInErrorCode, string> = {
  'invalid-credential': 'メールアドレスかパスワードが違います',
  disabled: 'この利用者は停止されています。管理者に確かめてください',
  'not-ready': 'この利用者はまだ使えません。管理者に確かめてください',
  'too-many-requests': '何度も失敗したため、しばらく待ってからログインしてください',
  network: 'サーバーにつながりません。通信を確かめてください',
  unknown: 'ログインできませんでした。もう一度お試しください',
};
