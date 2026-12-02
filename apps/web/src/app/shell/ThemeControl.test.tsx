import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderApp } from '../../test/render-app';
import { themeStorageKey } from '../shared/domain/theme';

afterEach(() => {
  localStorage.clear();
  delete document.documentElement.dataset['theme'];
});

async function themeGroup() {
  return within(await screen.findByRole('group', { name: 'テーマ' }));
}

describe('テーマの切替', () => {
  it('保存した値が無ければ「OSに合わせる」が選ばれ、data-theme を付けない', async () => {
    renderApp();
    expect((await themeGroup()).getByRole('radio', { name: 'OSに合わせる' })).toBeChecked();
    expect(document.documentElement.dataset['theme']).toBeUndefined();
  });

  it.each([
    ['ダーク', 'dark'],
    ['ライト', 'light'],
  ] as const)(
    '「%s」を選ぶと、html の data-theme が %s になり、保存される',
    async (label, theme) => {
      const user = userEvent.setup();
      renderApp();
      await user.click((await themeGroup()).getByRole('radio', { name: label }));
      expect(document.documentElement.dataset['theme']).toBe(theme);
      expect(localStorage.getItem(themeStorageKey)).toBe(theme);
    },
  );

  it('「OSに合わせる」に戻すと、data-theme と保存した値を消す', async () => {
    const user = userEvent.setup();
    localStorage.setItem(themeStorageKey, 'dark');
    renderApp();
    const group = await themeGroup();
    expect(group.getByRole('radio', { name: 'ダーク' })).toBeChecked();
    await user.click(group.getByRole('radio', { name: 'OSに合わせる' }));
    expect(document.documentElement.dataset['theme']).toBeUndefined();
    expect(localStorage.getItem(themeStorageKey)).toBeNull();
  });

  it('キーボードの矢印だけで選べる', async () => {
    const user = userEvent.setup();
    renderApp();
    const group = await themeGroup();
    group.getByRole('radio', { name: 'OSに合わせる' }).focus();
    await user.keyboard('{ArrowRight}');
    expect(group.getByRole('radio', { name: 'ライト' })).toBeChecked();
    expect(document.documentElement.dataset['theme']).toBe('light');
  });
});
