import { render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router';
import { ReviewQueuePanel, type ReviewQueueItem } from './ReviewQueuePanel';

const makeItems = (count: number): ReviewQueueItem[] =>
  Array.from({ length: count }, (_, index) => ({
    id: `o${index}`,
    receiptNo: 1000 + index,
    customerName: `取引先${index}`,
    reason: '品番の候補が2件',
    wait: '5分',
    late: false,
  }));

function renderPanel(count: number, hidden = 0) {
  render(
    <MemoryRouter>
      <ReviewQueuePanel items={makeItems(count)} count={count + hidden} hidden={hidden} />
    </MemoryRouter>,
  );
}

describe('確認待ちのパネル', () => {
  it('5 件を超える注文も、ほか N件 にせず並べる', () => {
    renderPanel(12);
    const list = screen.getByRole('list', { name: '確認待ちの一覧' });
    expect(within(list).getAllByRole('listitem')).toHaveLength(12);
    expect(screen.queryByText(/^ほか/)).not.toBeInTheDocument();
  });

  it('上限を超えた分だけ ほか N件 を出す', () => {
    renderPanel(3, 4);
    expect(screen.getByText('ほか4件')).toBeInTheDocument();
  });

  it('見出しと「確認を始める」は、スクロールする一覧の外にある (行のリンクでキーボードが届くので tabindex は付けない)', () => {
    renderPanel(12);
    const list = screen.getByRole('list', { name: '確認待ちの一覧' });
    expect(list).not.toHaveAttribute('tabindex');
    expect(list).not.toContainElement(screen.getByRole('link', { name: '確認を始める' }));
    expect(list).not.toContainElement(screen.getByRole('heading', { name: '確認待ち 12件' }));
  });
});
