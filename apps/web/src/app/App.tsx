import { createBrowserRouter, RouterProvider } from 'react-router';
import { AppProviders } from './AppProviders';
import { routes } from './routes';
import type { DataSource } from './shared/data/data-source';
import type { FixtureDataSource } from './shared/data/fixture-data-source';
import { startFixtureSimulation } from './shared/data/fixture-simulation';
import { selectDataSource } from './shared/data/select-data-source';

const dataSource = selectDataSource(import.meta.env);
const router = createBrowserRouter(routes);

function isFixture(source: DataSource): source is FixtureDataSource {
  return 'setOrderSummaries' in source;
}

// 架空データ版は、URL に ?simulate=1 を付けたときだけ更新を模擬する (既定では動かさない)
if (isFixture(dataSource) && new URLSearchParams(window.location.search).get('simulate') === '1') {
  startFixtureSimulation(dataSource);
}

export function App() {
  return (
    <AppProviders dataSource={dataSource}>
      <RouterProvider router={router} />
    </AppProviders>
  );
}
