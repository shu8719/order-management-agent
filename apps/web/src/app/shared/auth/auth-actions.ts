import { createContext, useContext } from 'react';

/**
 * ログインとログアウトの操作。本物版 (Firebase Auth) だけが渡す。
 * 架空データ版は空で、ログイン画面は見た目だけになり、ログアウトのボタンも出さない。
 */
export interface AuthActions {
  /** 失敗は SignInError (shared/live/session.ts) */
  readonly signIn?: (email: string, password: string) => Promise<void>;
  readonly signOut?: () => Promise<void>;
}

export const AuthActionsContext = createContext<AuthActions>({});

export function useAuthActions(): AuthActions {
  return useContext(AuthActionsContext);
}
