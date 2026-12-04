import { act, screen, within } from '@testing-library/react';
import { orderSummary } from '../../test/order-summary';
import { renderApp } from '../../test/render-app';
import { createFixtureDataSource } from '../shared/data/fixture-data-source';

// Motion の useReducedMotion は最初の値をプロセスで覚えるので、OS の設定は module ごと差し替える
vi.mock('motion/react', async (importOriginal) => ({
  ...(await importOriginal<typeof import('motion/react')>()),
  useReducedMotion: () => true,
}));

const now = '2026-12-02T01:00:00Z';
const summaries = [
  orderSummary({ id: 'o1042', receiptNo: 1042, stage: 'matching', status: 'needs_review' }),
  orderSummary({ id: 'o1043', receiptNo: 1043, stage: 'extraction', status: 'processing' }),
];

describe('AIオフィス: 動きを減らす OS の設定', () => {
  beforeEach(() => localStorage.clear());

  it('ボタンは押していなくても、紙は途中を見せずに置かれ、ループも止まる', async () => {
    const dataSource = createFixtureDataSource({ orderSummaries: summaries });
    renderApp({ dataSource, now });
    await within(await screen.findByRole('region', { name: 'オフィス' })).findByRole('list', {
      name: '係の状態',
    });
    expect(screen.getByRole('button', { name: '動きを止める' })).toHaveAttribute(
      'aria-pressed',
      'false',
    );
    expect(document.querySelector('[data-paused="true"]')).not.toBeNull();
    expect(document.querySelector('[data-typing]')).toBeNull();
    act(() =>
      dataSource.setOrderSummaries(
        summaries.map((s) => (s.id === 'o1042' ? { ...s, stage: 'reply' as const } : s)),
      ),
    );
    const paper = document.querySelector('[data-paper="1042"]');
    expect(paper).toHaveAttribute('data-desk', 'reply');
    expect(paper).toHaveAttribute('data-travel', '0');
  });
});
