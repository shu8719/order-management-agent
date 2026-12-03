import { ForbiddenError } from '../data/data-source';

// API のリクエストに Firebase の ID トークンを付ける fetch (openapi-fetch の fetch に渡す)。
// 401 (本人と認められない) は、トークンを取り直して 1 回だけ再試行し、それでも断られたらログイン画面へ戻す。
// ログイン画面へ移るので、そのリクエストは終わらせない (画面ごとに失敗を扱わなくてよいように)。
// 403 (役割が足りない) はログアウトせず、ForbiddenError を投げて呼び出し元へ返す
// (画面は「この操作の権限がありません」と出す)。

export interface AuthorizedFetchOptions {
  /** ID トークン。forceRefresh なら取り直す (getIdToken(true))。ログインしていなければ null */
  readonly getIdToken: (forceRefresh: boolean) => Promise<string | null>;
  /** 再試行しても 401 で断られた。ログアウトしてログイン画面へ戻す */
  readonly onUnauthorized: () => void;
  readonly fetch?: (request: Request) => Promise<Response>;
}

export function createAuthorizedFetch({
  getIdToken,
  onUnauthorized,
  fetch = (request) => globalThis.fetch(request),
}: AuthorizedFetchOptions): (request: Request) => Promise<Response> {
  // この fetch はログインごとに作るので、同時に断られても合図は 1 回だけ出す
  let notified = false;
  function giveUp(): Promise<Response> {
    if (!notified) onUnauthorized();
    notified = true;
    return new Promise(() => {
      // ログイン画面へ移るので、終わらせない
    });
  }

  // トークンを付けて送る。トークンを取れなければ (ログインしていない) null
  async function send(request: Request, forceRefresh: boolean): Promise<Response | null> {
    const token = await getIdToken(forceRefresh);
    if (token === null) return null;
    const authorized = new Request(request);
    authorized.headers.set('Authorization', `Bearer ${token}`);
    return fetch(authorized);
  }

  // 403 は呼び出し元へ ForbiddenError で返し、ほかはそのまま返す
  function settle(response: Response): Response {
    if (response.status === 403) throw new ForbiddenError();
    return response;
  }

  return async (request) => {
    // 本文は一度しか読めないので、再試行に備えて送る前に写しを取る
    const retry = request.clone();
    const first = await send(request, false);
    if (first === null) return giveUp();
    if (first.status !== 401) return settle(first);
    const second = await send(retry, true);
    if (second === null || second.status === 401) return giveUp();
    return settle(second);
  };
}
