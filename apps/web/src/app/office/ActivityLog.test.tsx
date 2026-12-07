import { render, screen, within } from '@testing-library/react';
import { ActivityLog, type ActivityLogEntry } from './ActivityLog';

const entries: ActivityLogEntry[] = Array.from({ length: 30 }, (_, index) => ({
  id: `a${index}`,
  at: '2026-12-02T01:00:00Z',
  time: '10:00',
  agent: '受付係',
  message: `#${1000 + index} の注文書を受け取りました`,
}));

describe('活動ログ', () => {
  it('渡された行をすべて、キーボードで届くスクロール領域の中に並べる', () => {
    render(<ActivityLog entries={entries} />);
    const list = screen.getByRole('list', { name: '活動ログの一覧' });
    expect(list).toHaveAttribute('tabindex', '0');
    expect(within(list).getAllByRole('listitem')).toHaveLength(30);
    expect(list).not.toContainElement(screen.getByRole('heading', { name: '活動ログ' }));
  });
});
