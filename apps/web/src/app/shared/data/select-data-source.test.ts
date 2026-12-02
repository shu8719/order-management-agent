import { selectDataSource } from './select-data-source';

describe('selectDataSource', () => {
  it('VITE_DATA_SOURCE が未指定なら架空データ版を選ぶ', () => {
    const dataSource = selectDataSource({});
    expect(dataSource.getCurrentUser().uid).toMatch(/^fixture-/);
  });

  it('VITE_DATA_SOURCE=fixture なら架空データ版を選ぶ', () => {
    const dataSource = selectDataSource({ VITE_DATA_SOURCE: 'fixture' });
    expect(dataSource.getCurrentUser().uid).toMatch(/^fixture-/);
  });

  it('VITE_DATA_SOURCE=live なら本物版を選び、まだ未実装なので呼ぶと throw する', () => {
    const dataSource = selectDataSource({ VITE_DATA_SOURCE: 'live' });
    expect(() => dataSource.getCurrentUser()).toThrow('本物版の入口はまだ実装していない');
  });

  it('VITE_DATA_SOURCE が知らない値なら throw する', () => {
    expect(() => selectDataSource({ VITE_DATA_SOURCE: 'firestore' })).toThrow('VITE_DATA_SOURCE');
  });

  it.each(['admin', 'approver', 'viewer'] as const)(
    'VITE_FIXTURE_ROLE=%s で架空データ版の利用者の役割を選ぶ',
    (role) => {
      const dataSource = selectDataSource({ VITE_FIXTURE_ROLE: role });
      expect(dataSource.getCurrentUser().role).toBe(role);
    },
  );

  it('VITE_FIXTURE_ROLE が未指定か知らない値なら approver にする', () => {
    expect(selectDataSource({}).getCurrentUser().role).toBe('approver');
    expect(selectDataSource({ VITE_FIXTURE_ROLE: 'owner' }).getCurrentUser().role).toBe('approver');
  });
});
