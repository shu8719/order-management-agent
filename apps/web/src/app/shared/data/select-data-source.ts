import { roles, type DataSource, type Role } from './data-source';
import { createFixtureDataSource } from './fixture-data-source';
import { officeFixture } from './fixture-office';
import { createLiveDataSource } from './live-data-source';

export interface DataSourceEnv {
  readonly VITE_DATA_SOURCE?: string;
  readonly VITE_FIXTURE_ROLE?: string;
}

function isRole(value: string | undefined): value is Role {
  return roles.some((role) => role === value);
}

function fixtureRole(value: string | undefined): Role {
  return isRole(value) ? value : 'approver';
}

/**
 * 環境変数から入口を選ぶ。VITE_DATA_SOURCE の未指定は fixture。
 * 架空データ版は、開いた時刻 (now) を基準にしたオフィスの架空データで始まる。
 */
export function selectDataSource(
  env: DataSourceEnv,
  now: Temporal.Instant = Temporal.Now.instant(),
): DataSource {
  const source = env.VITE_DATA_SOURCE ?? 'fixture';
  if (source === 'live') return createLiveDataSource();
  if (source !== 'fixture') {
    throw new Error(`VITE_DATA_SOURCE は fixture か live にする (今の値: ${source})`);
  }
  return createFixtureDataSource({
    role: fixtureRole(env.VITE_FIXTURE_ROLE),
    ...officeFixture(now),
  });
}
