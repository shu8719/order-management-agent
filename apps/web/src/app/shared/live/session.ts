import { roles, type CurrentUser, type Role, type Unsubscribe } from '../data/data-source';

/** ログイン中の利用者と会社。役割と会社は ID トークンのカスタムクレームから読む (設計書 11 章) */
export interface Session extends CurrentUser {
  readonly tenantId: string;
}

export type AuthState =
  | { readonly status: 'loading' }
  | { readonly status: 'signedOut' }
  | { readonly status: 'signedIn'; readonly session: Session };

export type SignInErrorCode =
  'invalid-credential' | 'disabled' | 'not-ready' | 'too-many-requests' | 'network' | 'unknown';

/** ログインできなかった。code で画面の文を選ぶ */
export class SignInError extends Error {
  readonly code: SignInErrorCode;

  constructor(code: SignInErrorCode) {
    super(`sign-in failed: ${code}`);
    this.name = 'SignInError';
    this.code = code;
  }
}

/**
 * 認証の入口 (本物版は Firebase Auth、テストは差し替え)。
 * 状態は useSyncExternalStore で読めるよう、変化の通知と今の値で渡す。
 */
export interface AuthClient {
  subscribe(onChange: () => void): Unsubscribe;
  getState(): AuthState;
  /** メールアドレスとパスワードでログインする。失敗は SignInError */
  signIn(email: string, password: string): Promise<void>;
  signOut(): Promise<void>;
  /** ID トークン。forceRefresh なら取り直す。ログインしていなければ null */
  getIdToken(forceRefresh: boolean): Promise<string | null>;
}

interface UserInfo {
  readonly uid: string;
  readonly displayName: string | null;
  readonly email: string | null;
}

function isRole(value: unknown): value is Role {
  return roles.some((role) => role === value);
}

/** クレームの tenantId と role から利用者を作る。どちらかが欠けているか正しくなければ null。 */
function isTenantId(value: unknown): value is string {
  return typeof value === 'string' && value !== '';
}

function displayNameOf(user: UserInfo): string {
  return user.displayName ?? user.email ?? '';
}

export function sessionFromClaims(user: UserInfo, claims: Record<string, unknown>): Session | null {
  const { tenantId, role, tenantName } = claims;
  if (!isTenantId(tenantId) || !isRole(role)) return null;
  return {
    uid: user.uid,
    displayName: displayNameOf(user),
    role,
    tenantId,
    // 会社名はクレームに無いことがある (contract に会社名を返す API がまだ無い)
    tenantName: typeof tenantName === 'string' ? tenantName : '',
  };
}

const signInErrors: Record<string, SignInErrorCode> = {
  'auth/invalid-credential': 'invalid-credential',
  'auth/wrong-password': 'invalid-credential',
  'auth/user-not-found': 'invalid-credential',
  'auth/invalid-email': 'invalid-credential',
  'auth/user-disabled': 'disabled',
  'auth/too-many-requests': 'too-many-requests',
  'auth/network-request-failed': 'network',
};

/** Firebase Auth の失敗 (code: auth/...) を、画面の文の種類に分ける。 */
export function signInErrorOf(error: unknown): SignInErrorCode {
  const code =
    typeof error === 'object' && error !== null && 'code' in error ? String(error.code) : '';
  return signInErrors[code] ?? 'unknown';
}
