import { selectDataSource } from './select-data-source';

function fixtureOf(choice: ReturnType<typeof selectDataSource>) {
  if (choice.kind !== 'fixture') throw new Error('架空データ版にならない');
  return choice.dataSource;
}

const liveEnv = {
  VITE_DATA_SOURCE: 'live',
  VITE_API_BASE_URL: 'http://localhost:8000',
  VITE_FIREBASE_API_KEY: 'demo-key',
  VITE_FIREBASE_PROJECT_ID: 'demo-juhacchu',
};

describe('selectDataSource', () => {
  it('VITE_DATA_SOURCE が未指定なら架空データ版を選ぶ', () => {
    expect(fixtureOf(selectDataSource({})).getCurrentUser().uid).toMatch(/^fixture-/);
  });

  it('VITE_DATA_SOURCE=fixture なら架空データ版を選ぶ', () => {
    const choice = selectDataSource({ VITE_DATA_SOURCE: 'fixture' });
    expect(fixtureOf(choice).getCurrentUser().uid).toMatch(/^fixture-/);
  });

  it('VITE_DATA_SOURCE=live なら本物版を選び、API と Firebase の設定を読む', () => {
    expect(selectDataSource(liveEnv)).toEqual({
      kind: 'live',
      config: {
        apiBaseUrl: 'http://localhost:8000',
        firebase: { apiKey: 'demo-key', projectId: 'demo-juhacchu', authDomain: undefined },
        emulators: { authUrl: null, firestoreHost: null },
      },
    });
  });

  it('エミュレータの場所があれば、エミュレータにつなぐ設定にする', () => {
    const choice = selectDataSource({
      ...liveEnv,
      VITE_FIREBASE_AUTH_EMULATOR_URL: 'http://127.0.0.1:9099',
      VITE_FIRESTORE_EMULATOR_HOST: '127.0.0.1:8080',
    });
    expect(choice.kind === 'live' && choice.config.emulators).toEqual({
      authUrl: 'http://127.0.0.1:9099',
      firestoreHost: '127.0.0.1:8080',
    });
  });

  it('VITE_API_BASE_URL が未指定なら、同じ場所の /api を使う (dev server が backend へ中継する)', () => {
    const choice = selectDataSource({ ...liveEnv, VITE_API_BASE_URL: undefined });
    expect(choice.kind === 'live' && choice.config.apiBaseUrl).toBe('/api');
  });

  it('本物版に要る設定が足りなければ、足りない名前を挙げて throw する', () => {
    expect(() => selectDataSource({ VITE_DATA_SOURCE: 'live' })).toThrow(
      'VITE_FIREBASE_API_KEY, VITE_FIREBASE_PROJECT_ID',
    );
  });

  it('VITE_DATA_SOURCE が知らない値なら throw する', () => {
    expect(() => selectDataSource({ VITE_DATA_SOURCE: 'firestore' })).toThrow('VITE_DATA_SOURCE');
  });

  it.each(['admin', 'approver', 'viewer'] as const)(
    'VITE_FIXTURE_ROLE=%s で架空データ版の利用者の役割を選ぶ',
    (role) => {
      const choice = selectDataSource({ VITE_FIXTURE_ROLE: role });
      expect(fixtureOf(choice).getCurrentUser().role).toBe(role);
    },
  );

  it('VITE_FIXTURE_ROLE が未指定か知らない値なら approver にする', () => {
    expect(fixtureOf(selectDataSource({})).getCurrentUser().role).toBe('approver');
    const owner = selectDataSource({ VITE_FIXTURE_ROLE: 'owner' });
    expect(fixtureOf(owner).getCurrentUser().role).toBe('approver');
  });
});
