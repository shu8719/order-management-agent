import { createBrowserRouter, RouterProvider } from 'react-router';
import { AppProviders } from './AppProviders';
import { routes } from './routes';
import { selectDataSource } from './shared/data/select-data-source';

const dataSource = selectDataSource(import.meta.env);
const router = createBrowserRouter(routes);

export function App() {
  return (
    <AppProviders dataSource={dataSource}>
      <RouterProvider router={router} />
    </AppProviders>
  );
}
