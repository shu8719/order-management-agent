import { act, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { createMemoryRouter, type RouteObject } from 'react-router';
import type { DataSource } from './shared/data/data-source';
import { createFixtureDataSource } from './shared/data/fixture-data-source';
import { createLiveDataSource } from './shared/data/live-data-source';
import { createApiClient } from './shared/live/api-client';
import { createAuthorizedFetch } from './shared/live/authorized-fetch';
import type { FirestoreReader } from './shared/live/firestore-reader';
import { SignInError, type AuthClient, type AuthState, type Session } from './shared/live/session';
import { fixedClock } from './shared/time/clock';
import { AuthenticatedApp } from './AuthenticatedApp';

function noop() {
  // 何もしない (購読の解除や、渡された値を使わない購読)
}

const sato: Session = {
  uid: 'u1',
  displayName: '佐藤 花子',
  role: 'approver',
  tenantId: 't1',
  tenantName: 'サンプル精工株式会社',
};

/** Firebase Auth の差し替え。パスワードが secret ならログインできる */
function fakeAuth(initial: AuthState, session: Session = sato) {
  let state = initial;
  const listeners = new Set<() => void>();
  const set = (next: AuthState) => {
    state = next;
    listeners.forEach((listener) => listener());
  };
  const auth: AuthClient & { set: typeof set } = {
    set,
    subscribe(onChange) {
      listeners.add(onChange);
      return () => listeners.delete(onChange);
    },
    getState: () => state,
    signIn: vi.fn(async (_email: string, password: string) => {
      if (password !== 'secret') throw new SignInError('invalid-credential');
      set({ status: 'signedIn', session });
    }),
    signOut: vi.fn(async () => set({ status: 'signedOut' })),
    getIdToken: vi.fn(async (forceRefresh: boolean) => (forceRefresh ? 'fresh' : 'stale')),
  };
  return auth;
}

/** ログインの前後で作り直すルーターが、同じ URL から始まるようにする (ブラウザの URL の代わり) */
function memoryRouters(start: string) {
  const location = { path: start };
  const createRouter = (routes: RouteObject[]) => {
    const router = createMemoryRouter(routes, { initialEntries: [location.path] });
    router.subscribe((state) => {
      location.path = state.location.pathname + state.location.search;
    });
    return router;
  };
  return { location, createRouter };
}

function renderAuthenticated(
  auth: AuthClient,
  start: string,
  createDataSource: (session: Session) => DataSource = (session) =>
    createFixtureDataSource({ role: session.role }),
) {
  const routers = memoryRouters(start);
  render(
    <AuthenticatedApp
      auth={auth}
      createDataSource={createDataSource}
      createRouter={routers.createRouter}
      clock={fixedClock('2026-12-02T01:00:00Z')}
    />,
  );
  return { location: routers.location, user: userEvent.setup() };
}

async function logIn(user: ReturnType<typeof userEvent.setup>, password = 'secret') {
  await user.type(await screen.findByLabelText('メールアドレス'), 'sato@example.com');
  await user.type(screen.getByLabelText('パスワード'), password);
  await user.click(screen.getByRole('button', { name: 'ログイン' }));
}

describe('本物版: ログインの状態による切り替え', () => {
  it('ログインの状態を確かめている間は、読み込み中と出す', () => {
    renderAuthenticated(fakeAuth({ status: 'loading' }), '/');
    expect(screen.getByText('読み込んでいます')).toBeInTheDocument();
  });

  it('ログインしていなければ、どの画面を開いてもログイン画面へ移る', async () => {
    const { location } = renderAuthenticated(fakeAuth({ status: 'signedOut' }), '/orders');
    expect(await screen.findByRole('button', { name: 'ログイン' })).toBeInTheDocument();
    expect(location.path).toBe('/login?next=%2Forders');
  });

  it('ログインすると、開こうとしていた画面へ移り、トークンの役割で入口を作る', async () => {
    const createDataSource = vi.fn((session: Session) =>
      createFixtureDataSource({ role: session.role }),
    );
    const auth = fakeAuth({ status: 'signedOut' }, { ...sato, role: 'viewer' });
    const { location, user } = renderAuthenticated(auth, '/orders', createDataSource);
    await logIn(user);
    expect(await screen.findByRole('heading', { level: 1, name: '注文一覧' })).toBeInTheDocument();
    expect(location.path).toBe('/orders');
    expect(createDataSource).toHaveBeenCalledWith({ ...sato, role: 'viewer' });
    // viewer にはアップロードが出ない
    expect(screen.queryByRole('button', { name: '注文書をアップロード' })).not.toBeInTheDocument();
  });

  it('メールアドレスかパスワードが違えば、そう出してログイン画面に留まる', async () => {
    const { location, user } = renderAuthenticated(fakeAuth({ status: 'signedOut' }), '/login');
    await logIn(user, 'wrong');
    expect(await screen.findByRole('alert')).toHaveTextContent(
      'メールアドレスかパスワードが違います',
    );
    expect(location.path).toBe('/login');
  });

  it('ログイン中にログイン画面を開くと、AIオフィスへ移る', async () => {
    const { location } = renderAuthenticated(
      fakeAuth({ status: 'signedIn', session: sato }),
      '/login',
    );
    expect(
      await screen.findByRole('heading', { level: 1, name: 'AIオフィス' }),
    ).toBeInTheDocument();
    expect(location.path).toBe('/');
  });

  it('ログアウトすると、ログイン画面へ戻る', async () => {
    const auth = fakeAuth({ status: 'signedIn', session: sato });
    const { location, user } = renderAuthenticated(auth, '/orders');
    await user.click(await screen.findByRole('button', { name: 'ログアウト' }));
    expect(await screen.findByRole('button', { name: 'ログイン' })).toBeInTheDocument();
    expect(auth.signOut).toHaveBeenCalled();
    expect(location.path).toBe('/login?next=%2Forders');
  });
});

describe('本物版: API に断られたとき', () => {
  const noFirestore: FirestoreReader = {
    watchQuery: () => noop,
    watchDoc: () => noop,
  };

  it.each([401, 403])(
    'API が %i を返し、トークンを取り直しても断られたら、ログイン画面へ戻す',
    async (status) => {
      const auth = fakeAuth({ status: 'signedIn', session: sato });
      const fetch = vi.fn(async () => new Response('{"detail":"x"}', { status }));
      const createDataSource = (session: Session) =>
        createLiveDataSource({
          session,
          firestore: noFirestore,
          api: createApiClient({
            baseUrl: 'https://api.example.com',
            fetch: createAuthorizedFetch({
              getIdToken: auth.getIdToken,
              onUnauthorized: () => void auth.signOut(),
              fetch,
            }),
          }),
        });
      const { location } = renderAuthenticated(auth, '/orders', createDataSource);
      expect(await screen.findByRole('button', { name: 'ログイン' })).toBeInTheDocument();
      expect(auth.getIdToken).toHaveBeenCalledWith(true);
      expect(auth.signOut).toHaveBeenCalledTimes(1);
      expect(location.path).toBe('/login?next=%2Forders');
    },
  );

  it('ログアウトしたあとにログインし直すと、新しい利用者で入口を作り直す', async () => {
    const createDataSource = vi.fn((session: Session) =>
      createFixtureDataSource({ role: session.role }),
    );
    const auth = fakeAuth({ status: 'signedIn', session: sato });
    renderAuthenticated(auth, '/', createDataSource);
    await screen.findByRole('heading', { level: 1, name: 'AIオフィス' });
    act(() => auth.set({ status: 'signedOut' }));
    await screen.findByRole('button', { name: 'ログイン' });
    act(() => auth.set({ status: 'signedIn', session: { ...sato, uid: 'u2', role: 'admin' } }));
    await screen.findByRole('heading', { level: 1, name: 'AIオフィス' });
    expect(createDataSource).toHaveBeenLastCalledWith({ ...sato, uid: 'u2', role: 'admin' });
  });
});
