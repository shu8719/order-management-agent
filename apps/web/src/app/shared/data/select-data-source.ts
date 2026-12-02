import { roles, type DataSource, type Role } from './data-source';
import { createFixtureDataSource } from './fixture-data-source';
import { createLiveDataSource } from './live-data-source';

export interface DataSourceEnv {
  readonly VITE_DATA_SOURCE?: string;
  readonly VITE_FIXTURE_ROLE?: string;
}

function isRole(value: string | undefined): value is Role {
  return roles.some((role) => role === value);
}

/** 環境変数から入口を選ぶ。VITE_DATA_SOURCE の未指定は fixture。 */
export function selectDataSource(env: DataSourceEnv): DataSource {
  const source = env.VITE_DATA_SOURCE ?? 'fixture';
  if (source === 'live') return createLiveDataSource();
  if (source !== 'fixture') {
    throw new Error(`VITE_DATA_SOURCE は fixture か live にする (今の値: ${source})`);
  }
  const role = isRole(env.VITE_FIXTURE_ROLE) ? env.VITE_FIXTURE_ROLE : 'approver';
  return createFixtureDataSource({ role });
}
