import createClient, { type Client } from 'openapi-fetch';
import type { paths } from '../contract/api';

// API のクライアント。contract/ から生成した型 (paths) に基づく openapi-fetch を使う。

export type ApiClient = Client<paths>;

export function createApiClient({
  baseUrl,
  fetch,
}: {
  baseUrl: string;
  fetch: (request: Request) => Promise<Response>;
}): ApiClient {
  return createClient<paths>({ baseUrl, fetch });
}

/** API が断った (状態コードと、応答の本文を持つ)。 */
export class ApiError extends Error {
  readonly status: number;
  readonly body: unknown;

  constructor(status: number, body: unknown) {
    super(`API error ${status}`);
    this.name = 'ApiError';
    this.status = status;
    this.body = body;
  }
}

/** 応答の detail (FastAPI の HTTPException) */
export function detailOf(body: unknown): string | null {
  if (typeof body !== 'object' || body === null || !('detail' in body)) return null;
  return typeof body.detail === 'string' ? body.detail : null;
}

export interface FetchResult<T> {
  readonly data?: T;
  readonly error?: unknown;
  readonly response: Response;
}

/** 成功なら data を返し、断られたら ApiError を投げる。 */
export function unwrap<T>(result: FetchResult<T>): T {
  if (!result.response.ok || result.data === undefined) {
    throw new ApiError(result.response.status, result.error);
  }
  return result.data;
}
