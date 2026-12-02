import { createContext, use, type ReactNode } from 'react';
import type { DataSource } from './data-source';

const DataSourceContext = createContext<DataSource | null>(null);

export function DataSourceProvider({
  dataSource,
  children,
}: {
  dataSource: DataSource;
  children: ReactNode;
}) {
  return <DataSourceContext value={dataSource}>{children}</DataSourceContext>;
}

// eslint-disable-next-line react-refresh/only-export-components -- Provider と対になる読み出しの hook
export function useDataSource(): DataSource {
  const dataSource = use(DataSourceContext);
  if (!dataSource) throw new Error('DataSourceProvider の外で使っている');
  return dataSource;
}
