import { Navigate, useLocation, useSearchParams } from 'react-router';

// 本物版のログインの前後の移動。loader ではなく描画で移す (初回の描画で待ち表示を要らなくするため)。

/** ログインしていないとき、開こうとしていた URL を next に持ってログイン画面へ移す */
export function RedirectToLogin() {
  const { pathname, search } = useLocation();
  return <Navigate to={`/login?next=${encodeURIComponent(pathname + search)}`} replace />;
}

/** ログイン後に戻る画面。アプリの中の URL (/ で始まり // で始まらない) だけを許す */
function safeNext(next: string | null): string {
  return next?.startsWith('/') && !next.startsWith('//') ? next : '/';
}

/** ログインしているのにログイン画面を開いたら、next (無ければ AIオフィス) へ移す */
export function RedirectAfterLogin() {
  const [params] = useSearchParams();
  return <Navigate to={safeNext(params.get('next'))} replace />;
}
