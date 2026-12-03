import { useMemo, useState, useSyncExternalStore } from 'react';
import { createBrowserRouter, RouterProvider, type RouteObject } from 'react-router';
import { AppProviders } from './AppProviders';
import { signedInRoutes, signedOutRoutes } from './routes';
import { AuthActionsContext, type AuthActions } from './shared/auth/auth-actions';
import type { DataSource } from './shared/data/data-source';
import type { AuthClient, Session } from './shared/live/session';
import { systemClock, type Clock } from './shared/time/clock';

type Router = ReturnType<typeof createBrowserRouter>;

interface AuthenticatedAppProps {
  readonly auth: AuthClient;
  /** ログインした利用者 (トークンから読んだ役割と会社) で、データの入口を作る */
  readonly createDataSource: (session: Session) => DataSource;
  /** ルーターを作る。既定はブラウザの URL を使うルーターで、テストではメモリ上のルーター */
  readonly createRouter?: (routes: RouteObject[]) => Router;
  readonly clock?: Clock;
}

const browserRouter = (routes: RouteObject[]) => createBrowserRouter(routes);

function SignedOut({ createRouter }: { createRouter: (routes: RouteObject[]) => Router }) {
  const [router] = useState(() => createRouter(signedOutRoutes));
  return <RouterProvider router={router} />;
}

function SignedIn({
  session,
  createDataSource,
  createRouter,
  clock,
}: Required<Omit<AuthenticatedAppProps, 'auth'>> & { session: Session }) {
  const [dataSource] = useState(() => createDataSource(session));
  const [router] = useState(() => createRouter(signedInRoutes));
  return (
    <AppProviders dataSource={dataSource} clock={clock}>
      <RouterProvider router={router} />
    </AppProviders>
  );
}

function sessionKey(session: Session): string {
  return [session.uid, session.tenantId, session.role].join(':');
}

/**
 * 本物版の根元。ログインの状態で、ログイン画面と各画面を切り替える。
 * ログインし直すたびに (利用者・会社・役割が変わりうるので)、入口とルーターを作り直す。
 */
export function AuthenticatedApp({
  auth,
  createDataSource,
  createRouter = browserRouter,
  clock = systemClock,
}: AuthenticatedAppProps) {
  const state = useSyncExternalStore(auth.subscribe, auth.getState);
  const actions = useMemo<AuthActions>(
    () => ({
      signIn: (email, password) => auth.signIn(email, password),
      signOut: () => auth.signOut(),
    }),
    [auth],
  );
  if (state.status === 'loading') {
    return (
      <p className="app-loading" role="status">
        読み込んでいます
      </p>
    );
  }
  return (
    <AuthActionsContext value={actions}>
      {state.status === 'signedOut' ? (
        <SignedOut createRouter={createRouter} />
      ) : (
        <SignedIn
          key={sessionKey(state.session)}
          session={state.session}
          createDataSource={createDataSource}
          createRouter={createRouter}
          clock={clock}
        />
      )}
    </AuthActionsContext>
  );
}
