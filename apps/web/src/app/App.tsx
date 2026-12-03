import { lazy, Suspense, useState } from 'react';
import { createBrowserRouter, RouterProvider } from 'react-router';
import { AppProviders } from './AppProviders';
import { routes } from './routes';
import type { FixtureDataSource } from './shared/data/fixture-data-source';
import { startFixtureSimulation } from './shared/data/fixture-simulation';
import { selectDataSource } from './shared/data/select-data-source';

const choice = selectDataSource(import.meta.env);

// 本物版は Firebase の SDK を含むので、本物版のときだけ別の chunk として読み込む
const LiveApp = lazy(() => import('./LiveApp').then((module) => ({ default: module.LiveApp })));

function FixtureApp({ dataSource }: { dataSource: FixtureDataSource }) {
  const [router] = useState(() => createBrowserRouter(routes));
  return (
    <AppProviders dataSource={dataSource}>
      <RouterProvider router={router} />
    </AppProviders>
  );
}

// 架空データ版は、URL に ?simulate=1 を付けたときだけ更新を模擬する (既定では動かさない)
if (
  choice.kind === 'fixture' &&
  new URLSearchParams(window.location.search).get('simulate') === '1'
) {
  startFixtureSimulation(choice.dataSource);
}

export function App() {
  if (choice.kind === 'fixture') return <FixtureApp dataSource={choice.dataSource} />;
  return (
    <Suspense
      fallback={
        <p className="app-loading" role="status">
          読み込んでいます
        </p>
      }
    >
      <LiveApp config={choice.config} />
    </Suspense>
  );
}
