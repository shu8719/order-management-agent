import { screen, within } from '@testing-library/react';
import { renderApp } from '../../test/render-app';
import type { OrderSummary } from '../shared/data/data-source';
import { createFixtureDataSource } from '../shared/data/fixture-data-source';

function summary(id: string, updatedAt: string): OrderSummary {
  return {
    id,
    receiptNo: 1000,
    customerName: '架空工業',
    receivedAt: '2026-12-02T00:00:00Z',
    source: 'upload',
    lineCount: 1,
    amount: null,
    stage: 'extraction',
    status: 'processing',
    progressText: null,
    reviewReason: null,
    updatedAt,
    batchApprovable: false,
    version: 1,
  };
}

describe('共通の枠', () => {
  it.each([
    ['admin', '鈴木 一郎', '管理者'],
    ['approver', '佐藤 花子', '受注担当'],
    ['viewer', '高橋 健', '閲覧者'],
  ] as const)(
    '{ role: %s } の入口から、ナビ下部に利用者名と役割が出る',
    async (role, name, label) => {
      renderApp({ dataSource: createFixtureDataSource({ role }) });
      const user = await screen.findByRole('region', { name: 'ログイン中の利用者' });
      expect(within(user).getByText(name)).toBeInTheDocument();
      expect(within(user).getByText(label)).toBeInTheDocument();
    },
  );

  it('上部の帯に、会社名が出る', async () => {
    renderApp();
    const banner = await screen.findByRole('banner');
    expect(within(banner).getByText('サンプル精工株式会社')).toBeInTheDocument();
  });

  it('上部の帯に、検索欄と「注文書をアップロード」がある', async () => {
    renderApp();
    const banner = await screen.findByRole('banner');
    expect(
      within(banner).getByRole('searchbox', { name: '注文番号・取引先で検索' }),
    ).toBeInTheDocument();
    expect(
      within(banner).getByRole('button', { name: '注文書をアップロード' }),
    ).toBeInTheDocument();
  });

  it('上部の最終更新時刻は、orderSummaries の updatedAt の最新値を東京の時刻で出す', async () => {
    renderApp({
      dataSource: createFixtureDataSource({
        orderSummaries: [
          summary('a', '2026-12-02T00:05:00Z'),
          summary('b', '2026-12-02T00:41:00Z'),
          summary('c', '2026-12-01T23:59:00Z'),
        ],
      }),
    });
    const banner = await screen.findByRole('banner');
    const time = within(banner).getByText('12/2 9:41');
    expect(time).toHaveAttribute('datetime', '2026-12-02T00:41:00Z');
    expect(within(banner).getByText(/最終更新/)).toBeInTheDocument();
  });

  it('注文がなければ、最終更新時刻を出さず、見えない場所取りだけ置く', async () => {
    renderApp();
    const banner = await screen.findByRole('banner');
    // 時刻は出さない。幅だけを取る見えない場所取り (aria-hidden) が残る
    expect(banner.querySelector('time')).toBeNull();
    expect(within(banner).queryByText(/最終更新/)).toHaveAttribute('aria-hidden', 'true');
  });

  it('本文の領域 (main) がある', async () => {
    renderApp();
    expect(await screen.findByRole('main')).toBeInTheDocument();
  });
});
