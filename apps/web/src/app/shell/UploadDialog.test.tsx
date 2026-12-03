import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderApp } from '../../test/render-app';
import { ForbiddenError } from '../shared/data/data-source';
import { createFixtureDataSource } from '../shared/data/fixture-data-source';
import { maxUploadBytes } from '../shared/domain/upload';

function pdf(name = 'order.pdf', size = 100) {
  return new File([new Uint8Array(size)], name, { type: 'application/pdf' });
}

async function openUpload(role: 'approver' | 'admin' = 'approver') {
  const user = userEvent.setup({ applyAccept: false });
  const dataSource = createFixtureDataSource({ role });
  const result = renderApp({ dataSource });
  const banner = await screen.findByRole('banner');
  await user.click(within(banner).getByRole('button', { name: '注文書をアップロード' }));
  const dialog = within(await screen.findByRole('dialog', { name: '注文書をアップロード' }));
  return { user, dialog, dataSource, ...result };
}

describe('注文書のアップロード', () => {
  it('viewer には「注文書をアップロード」を出さない', async () => {
    renderApp({ dataSource: createFixtureDataSource({ role: 'viewer' }) });
    const banner = await screen.findByRole('banner');
    expect(
      within(banner).queryByRole('button', { name: '注文書をアップロード' }),
    ).not.toBeInTheDocument();
  });

  it.each(['approver', 'admin'] as const)(
    '%s はダイアログを開いてファイルを送れる',
    async (role) => {
      const { user, dialog, dataSource } = await openUpload(role);
      const upload = vi.spyOn(dataSource, 'uploadDocument');
      await user.upload(dialog.getByLabelText('注文書のファイル'), pdf());
      await user.click(dialog.getByRole('button', { name: '送信' }));
      expect(upload).toHaveBeenCalledOnce();
      expect(await dialog.findByText(/^注文書を受け付けました（#\d+）$/)).toBeInTheDocument();
    },
  );

  it('役割が足りず断られたら (403)、「この操作の権限がありません」と出す', async () => {
    const { user, dialog, dataSource } = await openUpload();
    vi.spyOn(dataSource, 'uploadDocument').mockRejectedValue(new ForbiddenError());
    await user.upload(dialog.getByLabelText('注文書のファイル'), pdf());
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(await dialog.findByText('この操作の権限がありません')).toBeInTheDocument();
  });

  it('種類違いは送らずに知らせる', async () => {
    const { user, dialog, dataSource } = await openUpload();
    const upload = vi.spyOn(dataSource, 'uploadDocument');
    const input = dialog.getByLabelText('注文書のファイル');
    await user.upload(input, new File(['x'], 'order.docx', { type: 'application/msword' }));
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(upload).not.toHaveBeenCalled();
    expect(
      dialog.getByText(
        'この形式のファイルは受け付けられません。PDF・PNG・JPEG・TIFF を選んでください',
      ),
    ).toBeInTheDocument();
    expect(input).toHaveAttribute('aria-invalid', 'true');
  });

  it('20MB を超えるファイルは送らずに知らせる', async () => {
    const { user, dialog, dataSource } = await openUpload();
    const upload = vi.spyOn(dataSource, 'uploadDocument');
    const big = pdf('big.pdf');
    Object.defineProperty(big, 'size', { value: maxUploadBytes + 1 });
    await user.upload(dialog.getByLabelText('注文書のファイル'), big);
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(upload).not.toHaveBeenCalled();
    expect(dialog.getByText('ファイルが 20MB を超えています')).toBeInTheDocument();
  });

  it('サーバーのエラー (30 ページ超) を表示する', async () => {
    const { user, dialog } = await openUpload();
    await user.upload(dialog.getByLabelText('注文書のファイル'), pdf('too-many-pages.pdf'));
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(await dialog.findByText('ページ数が 30 ページを超えています')).toBeInTheDocument();
  });

  it('同じ注文書は「この注文書はすでに受信しています」と既存の注文の確認画面へのリンクを出す', async () => {
    const { user, dialog, router } = await openUpload();
    const input = dialog.getByLabelText('注文書のファイル');
    await user.upload(input, pdf());
    await user.click(dialog.getByRole('button', { name: '送信' }));
    const accepted = await dialog.findByText(/^注文書を受け付けました/);
    const receiptNo = /#(\d+)/.exec(accepted.textContent ?? '')?.[1];
    await user.upload(input, pdf());
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(await dialog.findByText('この注文書はすでに受信しています')).toBeInTheDocument();
    await user.click(dialog.getByRole('link', { name: new RegExp(`#${receiptNo}`) }));
    expect(router.state.location.pathname).toBe(`/orders/upload-${receiptNo}/review`);
  });
});
