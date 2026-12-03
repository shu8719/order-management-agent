import { ForbiddenError } from '../data/data-source';
import { createAuthorizedFetch } from './authorized-fetch';

// ログイン画面へ戻すときは、リクエストを終わらせない
async function stateOf(promise: Promise<unknown>): Promise<'settled' | 'pending'> {
  const settled = promise.then(
    () => 'settled' as const,
    () => 'settled' as const,
  );
  const pending = new Promise<'pending'>((resolve) => setTimeout(() => resolve('pending'), 20));
  return Promise.race([settled, pending]);
}

function setup(statuses: number[]) {
  const seen: { auth: string | null; body: string }[] = [];
  const fetch = vi.fn(async (request: Request) => {
    seen.push({ auth: request.headers.get('Authorization'), body: await request.text() });
    return new Response('{}', { status: statuses[seen.length - 1] ?? 200 });
  });
  let refreshed = 0;
  const getIdToken = vi.fn(async (forceRefresh: boolean) => {
    if (forceRefresh) refreshed += 1;
    return `token-${refreshed}`;
  });
  const onUnauthorized = vi.fn();
  const authorizedFetch = createAuthorizedFetch({ getIdToken, onUnauthorized, fetch });
  return { authorizedFetch, fetch, seen, getIdToken, onUnauthorized };
}

function post() {
  return new Request('https://api.example.com/orders/o1/approve', {
    method: 'POST',
    body: JSON.stringify({ version: 3 }),
  });
}

describe('API のリクエストにトークンを付ける fetch', () => {
  it('Authorization に Bearer トークンを付ける', async () => {
    const { authorizedFetch, seen, getIdToken } = setup([200]);
    const response = await authorizedFetch(post());
    expect(response.status).toBe(200);
    expect(seen).toEqual([{ auth: 'Bearer token-0', body: '{"version":3}' }]);
    expect(getIdToken).toHaveBeenCalledWith(false);
  });

  it('401 なら getIdToken(true) でトークンを取り直し、同じ本文で 1 回だけ再試行する', async () => {
    const { authorizedFetch, seen, getIdToken, onUnauthorized } = setup([401, 200]);
    const response = await authorizedFetch(post());
    expect(response.status).toBe(200);
    expect(getIdToken).toHaveBeenLastCalledWith(true);
    expect(seen).toEqual([
      { auth: 'Bearer token-0', body: '{"version":3}' },
      { auth: 'Bearer token-1', body: '{"version":3}' },
    ]);
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it('再試行も 401 で断られたら、ログイン画面へ戻す合図を出し、リクエストは終わらせない', async () => {
    const { authorizedFetch, fetch, onUnauthorized } = setup([401, 401, 200]);
    expect(await stateOf(authorizedFetch(post()))).toBe('pending');
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it('403 はログアウトせず ForbiddenError (役割が足りない。再試行もしない)', async () => {
    const { authorizedFetch, fetch, onUnauthorized } = setup([403, 200]);
    await expect(authorizedFetch(post())).rejects.toBeInstanceOf(ForbiddenError);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it('401 で取り直したあとに 403 なら、ログアウトせず ForbiddenError', async () => {
    const { authorizedFetch, fetch, onUnauthorized } = setup([401, 403]);
    await expect(authorizedFetch(post())).rejects.toBeInstanceOf(ForbiddenError);
    expect(fetch).toHaveBeenCalledTimes(2);
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it('トークンを取れない (ログインしていない) なら、送らずにログイン画面へ戻す', async () => {
    const fetch = vi.fn();
    const onUnauthorized = vi.fn();
    const authorizedFetch = createAuthorizedFetch({
      getIdToken: async () => null,
      onUnauthorized,
      fetch,
    });
    expect(await stateOf(authorizedFetch(post()))).toBe('pending');
    expect(fetch).not.toHaveBeenCalled();
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it('同時に送った複数のリクエストが断られても、ログイン画面へ戻す合図は 1 回だけ出す', async () => {
    const { authorizedFetch, onUnauthorized } = setup([401, 401, 401, 401, 401, 401]);
    await Promise.all([post(), post(), post()].map((request) => stateOf(authorizedFetch(request))));
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it('ほかの失敗 (409 など) は、そのまま返す', async () => {
    const { authorizedFetch, fetch, onUnauthorized } = setup([409]);
    expect((await authorizedFetch(post())).status).toBe(409);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(onUnauthorized).not.toHaveBeenCalled();
  });
});
