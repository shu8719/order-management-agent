import { roles, type Role } from './data-source';
import { createFixtureDataSource, type FixtureDataSource } from './fixture-data-source';
import { officeFixture } from './fixture-office';

export interface DataSourceEnv {
  readonly VITE_DATA_SOURCE?: string;
  readonly VITE_FIXTURE_ROLE?: string;
  /** 本物版の API。未指定なら同じ場所の /api (dev server は vite.config.ts で backend へ中継する) */
  readonly VITE_API_BASE_URL?: string;
  readonly VITE_FIREBASE_API_KEY?: string;
  readonly VITE_FIREBASE_PROJECT_ID?: string;
  readonly VITE_FIREBASE_AUTH_DOMAIN?: string;
  /** 手元の Firebase Auth エミュレータ (例: http://127.0.0.1:9099)。無ければ本物につなぐ */
  readonly VITE_FIREBASE_AUTH_EMULATOR_URL?: string;
  /** 手元の Firestore エミュレータ (例: 127.0.0.1:8080)。無ければ本物につなぐ */
  readonly VITE_FIRESTORE_EMULATOR_HOST?: string;
}

/** 本物版の設定 */
export interface LiveConfig {
  readonly apiBaseUrl: string;
  readonly firebase: {
    readonly apiKey: string;
    readonly projectId: string;
    readonly authDomain: string | undefined;
  };
  readonly emulators: {
    readonly authUrl: string | null;
    readonly firestoreHost: string | null;
  };
}

/**
 * 選んだ入口。本物版の入口は、ログインして利用者 (役割と会社) が分かってから作るので、
 * ここでは設定だけを返す (src/app/LiveApp.tsx)。
 */
export type DataSourceChoice =
  | { readonly kind: 'fixture'; readonly dataSource: FixtureDataSource }
  | { readonly kind: 'live'; readonly config: LiveConfig };

const requiredLiveEnv = ['VITE_FIREBASE_API_KEY', 'VITE_FIREBASE_PROJECT_ID'] as const;

/** 本物版の API の既定。backend の api は /api の下に置かれる */
const defaultApiBaseUrl = '/api';

function isRole(value: string | undefined): value is Role {
  return roles.some((role) => role === value);
}

function fixtureRole(value: string | undefined): Role {
  return isRole(value) ? value : 'approver';
}

function liveConfigOf(env: DataSourceEnv): LiveConfig {
  const missing = requiredLiveEnv.filter((name) => !env[name]);
  if (missing.length > 0) {
    throw new Error(`本物版 (VITE_DATA_SOURCE=live) に要る設定がない: ${missing.join(', ')}`);
  }
  return {
    apiBaseUrl: env.VITE_API_BASE_URL || defaultApiBaseUrl,
    firebase: {
      apiKey: env.VITE_FIREBASE_API_KEY!,
      projectId: env.VITE_FIREBASE_PROJECT_ID!,
      authDomain: env.VITE_FIREBASE_AUTH_DOMAIN,
    },
    emulators: {
      authUrl: env.VITE_FIREBASE_AUTH_EMULATOR_URL || null,
      firestoreHost: env.VITE_FIRESTORE_EMULATOR_HOST || null,
    },
  };
}

/**
 * 環境変数から入口を選ぶ。VITE_DATA_SOURCE の未指定は fixture。
 * 架空データ版は、開いた時刻 (now) を基準にしたオフィスの架空データで始まる。
 */
export function selectDataSource(
  env: DataSourceEnv,
  now: Temporal.Instant = Temporal.Now.instant(),
): DataSourceChoice {
  const source = env.VITE_DATA_SOURCE ?? 'fixture';
  if (source === 'live') return { kind: 'live', config: liveConfigOf(env) };
  if (source !== 'fixture') {
    throw new Error(`VITE_DATA_SOURCE は fixture か live にする (今の値: ${source})`);
  }
  const dataSource = createFixtureDataSource({
    role: fixtureRole(env.VITE_FIXTURE_ROLE),
    ...officeFixture(now),
  });
  return { kind: 'fixture', dataSource };
}
