import { render } from '@testing-library/react';
import { createMemoryRouter, RouterProvider } from 'react-router';
import { AppProviders } from '../app/AppProviders';
import { routes } from '../app/routes';
import type { DataSource } from '../app/shared/data/data-source';
import { createFixtureDataSource } from '../app/shared/data/fixture-data-source';

interface RenderAppOptions {
  readonly path?: string;
  readonly dataSource?: DataSource;
}

/** アプリ全体を、メモリ上のルーターで path を開いた状態で描画する。 */
export function renderApp({
  path = '/',
  dataSource = createFixtureDataSource(),
}: RenderAppOptions = {}) {
  const router = createMemoryRouter(routes, { initialEntries: [path] });
  const result = render(
    <AppProviders dataSource={dataSource}>
      <RouterProvider router={router} />
    </AppProviders>,
  );
  return { ...result, router };
}
