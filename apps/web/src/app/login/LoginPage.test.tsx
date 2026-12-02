import { screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderApp } from '../../test/render-app';

describe('ログイン画面', () => {
  it('メールアドレスとパスワードの入力欄と、ログインのボタンがある', async () => {
    renderApp({ path: '/login' });
    expect(await screen.findByLabelText('メールアドレス')).toHaveAttribute('type', 'email');
    expect(screen.getByLabelText('パスワード')).toHaveAttribute('type', 'password');
    expect(screen.getByRole('button', { name: 'ログイン' })).toBeInTheDocument();
  });

  it('「新規登録」は置かない', async () => {
    renderApp({ path: '/login' });
    await screen.findByRole('button', { name: 'ログイン' });
    expect(screen.queryByText(/新規登録/)).not.toBeInTheDocument();
  });

  it('ナビゲーションと上部の帯を持たない', async () => {
    renderApp({ path: '/login' });
    await screen.findByRole('button', { name: 'ログイン' });
    expect(screen.queryByRole('navigation', { name: 'メイン' })).not.toBeInTheDocument();
    expect(screen.queryByRole('banner')).not.toBeInTheDocument();
  });

  it('送信しても画面は移らない (見た目だけ)', async () => {
    const user = userEvent.setup();
    const { router } = renderApp({ path: '/login' });
    await user.type(await screen.findByLabelText('メールアドレス'), 'sato@example.com');
    await user.type(screen.getByLabelText('パスワード'), 'secret-password');
    await user.click(screen.getByRole('button', { name: 'ログイン' }));
    expect(router.state.location.pathname).toBe('/login');
  });
});
