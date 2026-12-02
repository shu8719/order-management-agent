import { render } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { AppProviders } from '../app/AppProviders';
import { routes } from '../app/routes';
import type { DataSource } from '../app/shared/data/data-source';
import { createFixtureDataSource } from '../app/shared/data/fixture-data-source';
import { fixedClock } from '../app/shared/time/clock';

interface RenderAppOptions {
  readonly path?: string;
  readonly dataSource?: DataSource;
  /** 画面が使う今の時刻 (ISO 8601)。テストの結果を毎回同じにするため固定する */
  readonly now?: string;
}

/** アプリ全体を、メモリ上のルーターで path を開いた状態で描画する。 */
export function renderApp({
  path = '/',
  dataSource = createFixtureDataSource(),
  now = '2026-12-02T01:00:00Z',
}: RenderAppOptions = {}) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const result = render(
    <AppProviders dataSource={dataSource} clock={fixedClock(now)}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { ...result, router };
}
