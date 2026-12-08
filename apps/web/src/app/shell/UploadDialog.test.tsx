import { fireEvent, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderApp } from '../../test/render-app';
import { ForbiddenError, type DocumentUploadResponse } from '../shared/data/data-source';
import { createFixtureDataSource } from '../shared/data/fixture-data-source';
import { maxUploadBytes } from '../shared/domain/upload';

function pdf(name = 'order.pdf', size = 100) {
  return new File([new Uint8Array(size)], name, { type: 'application/pdf' });
}

/** 外から解決できる Promise (送信中の状態を作るため) */
function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>((r) => {
    resolve = r;
  });
  return { promise, resolve };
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

function rows(dialog: ReturnType<typeof within>) {
  return within(dialog.getByRole('list')).getAllByRole('listitem');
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
      expect(await dialog.findByText(/^受け付けました（#\d+）$/)).toBeInTheDocument();
    },
  );

  it('複数のファイルを選んで送ると、選んだ順に 1 枚ずつ送り、行ごとに結果とまとめを出す', async () => {
    const { user, dialog, dataSource } = await openUpload();
    const upload = vi.spyOn(dataSource, 'uploadDocument');
    await user.upload(dialog.getByLabelText('注文書のファイル'), [
      pdf('a.pdf', 1),
      pdf('b.pdf', 2),
      pdf('c.pdf', 3),
    ]);
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(await dialog.findByText('3件中 3件受付、0件重複、0件送れず')).toBeInTheDocument();
    expect(upload.mock.calls.map(([file]) => file.name)).toEqual(['a.pdf', 'b.pdf', 'c.pdf']);
    const items = rows(dialog);
    expect(items).toHaveLength(3);
    items.forEach((row, index) => {
      expect(row).toHaveTextContent(['a.pdf', 'b.pdf', 'c.pdf'][index]);
      expect(row).toHaveTextContent(/受け付けました（#\d+）/);
    });
  });

  it('1 枚目を送り終えるまで 2 枚目を送らない', async () => {
    const { user, dialog, dataSource } = await openUpload();
    const first = deferred<DocumentUploadResponse>();
    const real = dataSource.uploadDocument;
    const upload = vi
      .spyOn(dataSource, 'uploadDocument')
      .mockImplementationOnce(() => first.promise)
      .mockImplementation(real);
    await user.upload(dialog.getByLabelText('注文書のファイル'), [
      pdf('a.pdf', 1),
      pdf('b.pdf', 2),
    ]);
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(await dialog.findByText('送信中…')).toBeInTheDocument();
    expect(upload).toHaveBeenCalledTimes(1);
    expect(rows(dialog)[1]).toHaveTextContent('待機中');
    first.resolve(await real(pdf('a.pdf', 1)));
    expect(await dialog.findByText(/^2件中 2件受付/)).toBeInTheDocument();
    expect(upload).toHaveBeenCalledTimes(2);
  });

  it('選んだ直後は各行が「待機中」、だめなファイルはその場で理由を出し、送らない', async () => {
    const { user, dialog, dataSource } = await openUpload();
    const upload = vi.spyOn(dataSource, 'uploadDocument');
    await user.upload(dialog.getByLabelText('注文書のファイル'), [
      pdf('a.pdf'),
      new File(['x'], 'b.docx', { type: 'application/msword' }),
    ]);
    const [a, b] = rows(dialog);
    expect(a).toHaveTextContent('待機中');
    expect(b).toHaveTextContent(
      'この形式のファイルは受け付けられません。PDF・PNG・JPEG・TIFF を選んでください',
    );
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(await dialog.findByText('2件中 1件受付、0件重複、1件送れず')).toBeInTheDocument();
    expect(upload).toHaveBeenCalledOnce();
  });

  it('51 件選ぶと 1 枚も送らず、上限の文を出す', async () => {
    const { user, dialog, dataSource } = await openUpload();
    const upload = vi.spyOn(dataSource, 'uploadDocument');
    const input = dialog.getByLabelText('注文書のファイル');
    await user.upload(
      input,
      Array.from({ length: 51 }, (_, i) => pdf(`o${i}.pdf`, i + 1)),
    );
    expect(
      dialog.getByText('一度に送れるのは 50 件までです（51 件選ばれています）'),
    ).toBeInTheDocument();
    expect(input).toHaveAttribute('aria-invalid', 'true');
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(upload).not.toHaveBeenCalled();
    expect(dialog.queryByRole('list')).not.toBeInTheDocument();
  });

  it('何も選ばずに送信すると「ファイルを選んでください」', async () => {
    const { user, dialog, dataSource } = await openUpload();
    const upload = vi.spyOn(dataSource, 'uploadDocument');
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(dialog.getByText('ファイルを選んでください')).toBeInTheDocument();
    expect(dialog.getByLabelText('注文書のファイル')).toHaveAttribute('aria-invalid', 'true');
    expect(upload).not.toHaveBeenCalled();
  });

  it('役割が足りず断られたら (403)、その行に「この操作の権限がありません」、残りは送らず「送っていません」', async () => {
    const { user, dialog, dataSource } = await openUpload();
    const real = dataSource.uploadDocument;
    const upload = vi
      .spyOn(dataSource, 'uploadDocument')
      .mockImplementationOnce(real)
      .mockRejectedValueOnce(new ForbiddenError())
      .mockImplementation(real);
    await user.upload(dialog.getByLabelText('注文書のファイル'), [
      pdf('a.pdf', 1),
      pdf('b.pdf', 2),
      pdf('c.pdf', 3),
    ]);
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(
      await dialog.findByText('3件中 1件受付、0件重複、1件送れず、1件未送信'),
    ).toBeInTheDocument();
    expect(upload).toHaveBeenCalledTimes(2);
    const [, b, c] = rows(dialog);
    expect(b).toHaveTextContent('この操作の権限がありません');
    expect(c).toHaveTextContent('送っていません');
  });

  it('途中の 1 枚が理由不明のエラーでも、その行だけ「送れませんでした」にして残りを送る', async () => {
    const { user, dialog, dataSource } = await openUpload();
    const real = dataSource.uploadDocument;
    const upload = vi
      .spyOn(dataSource, 'uploadDocument')
      .mockRejectedValueOnce(new Error('network'))
      .mockImplementation(real);
    await user.upload(dialog.getByLabelText('注文書のファイル'), [
      pdf('a.pdf', 1),
      pdf('b.pdf', 2),
    ]);
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(await dialog.findByText('2件中 1件受付、0件重複、1件送れず')).toBeInTheDocument();
    expect(upload).toHaveBeenCalledTimes(2);
    const [a, b] = rows(dialog);
    expect(a).toHaveTextContent('送れませんでした。通信を確かめてください');
    expect(b).toHaveTextContent(/受け付けました（#\d+）/);
  });

  it('種類違いは送らずに知らせる', async () => {
    const { user, dialog, dataSource } = await openUpload();
    const upload = vi.spyOn(dataSource, 'uploadDocument');
    await user.upload(
      dialog.getByLabelText('注文書のファイル'),
      new File(['x'], 'order.docx', { type: 'application/msword' }),
    );
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(upload).not.toHaveBeenCalled();
    expect(
      dialog.getByText(
        'この形式のファイルは受け付けられません。PDF・PNG・JPEG・TIFF を選んでください',
      ),
    ).toBeInTheDocument();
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

  it('同じファイルを 2 つ入れると、2 つ目は「この注文書はすでに受信しています」と確認画面へのリンクを出す', async () => {
    const { user, dialog, router } = await openUpload();
    await user.upload(dialog.getByLabelText('注文書のファイル'), [pdf(), pdf()]);
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(await dialog.findByText('2件中 1件受付、1件重複、0件送れず')).toBeInTheDocument();
    const [first, second] = rows(dialog);
    const receiptNo = /#(\d+)/.exec(first.textContent ?? '')?.[1];
    expect(second).toHaveTextContent('この注文書はすでに受信しています');
    await user.click(within(second).getByRole('link', { name: `#${receiptNo} の確認画面へ` }));
    expect(router.state.location.pathname).toBe(`/orders/upload-${receiptNo}/review`);
  });

  it('送り終わってから選び直すと、前の一覧とまとめが消える', async () => {
    const { user, dialog } = await openUpload();
    const input = dialog.getByLabelText('注文書のファイル');
    await user.upload(input, [pdf('a.pdf', 1), pdf('b.pdf', 2)]);
    await user.click(dialog.getByRole('button', { name: '送信' }));
    expect(await dialog.findByText(/^2件中 2件受付/)).toBeInTheDocument();
    await user.upload(input, pdf('c.pdf', 3));
    expect(dialog.queryByText(/^2件中/)).not.toBeInTheDocument();
    const items = rows(dialog);
    expect(items).toHaveLength(1);
    expect(items[0]).toHaveTextContent('c.pdf');
    expect(items[0]).toHaveTextContent('待機中');
  });

  it('まとめだけが aria-live の中にあり、一覧は live でない', async () => {
    const { user, dialog } = await openUpload();
    await user.upload(dialog.getByLabelText('注文書のファイル'), [pdf('a.pdf', 1)]);
    await user.click(dialog.getByRole('button', { name: '送信' }));
    const summary = await dialog.findByText('1件中 1件受付、0件重複、0件送れず');
    expect(summary.closest('[aria-live]')).toHaveAttribute('aria-live', 'polite');
    expect(dialog.getByRole('list').closest('[aria-live]')).toBeNull();
  });

  it('スクロールする一覧は名前を持ち、キーボードで届く', async () => {
    const { user, dialog } = await openUpload();
    await user.upload(dialog.getByLabelText('注文書のファイル'), [pdf('a.pdf', 1)]);
    expect(dialog.getByRole('list', { name: '送るファイルの一覧' })).toHaveAttribute(
      'tabindex',
      '0',
    );
  });
  describe('送信中', () => {
    async function startHeld(count = 3) {
      const opened = await openUpload();
      const { user, dialog, dataSource } = opened;
      const first = deferred<DocumentUploadResponse>();
      const real = dataSource.uploadDocument;
      const upload = vi
        .spyOn(dataSource, 'uploadDocument')
        .mockImplementationOnce(() => first.promise)
        .mockImplementation(real);
      const files = Array.from({ length: count }, (_, i) => pdf(`f${i}.pdf`, i + 1));
      await user.upload(dialog.getByLabelText('注文書のファイル'), files);
      await user.click(dialog.getByRole('button', { name: '送信' }));
      await dialog.findByText('送信中…');
      const finishFirst = async () => first.resolve(await real(files[0]));
      return { ...opened, upload, finishFirst };
    }

    it('送信中でないときは「中止」を出さない', async () => {
      const { user, dialog } = await openUpload();
      expect(dialog.queryByRole('button', { name: '中止' })).not.toBeInTheDocument();
      await user.upload(dialog.getByLabelText('注文書のファイル'), pdf());
      await user.click(dialog.getByRole('button', { name: '送信' }));
      await dialog.findByText(/^1件中 1件受付/);
      expect(dialog.queryByRole('button', { name: '中止' })).not.toBeInTheDocument();
    });

    it('「中止」を押すと、今の 1 枚は終わるまで待ち、残りは「送っていません」になる', async () => {
      const { user, dialog, upload, finishFirst } = await startHeld();
      await user.click(dialog.getByRole('button', { name: '中止' }));
      await finishFirst();
      expect(
        await dialog.findByText('3件中 1件受付、0件重複、0件送れず、2件未送信'),
      ).toBeInTheDocument();
      expect(upload).toHaveBeenCalledTimes(1);
      const [a, b, c] = rows(dialog);
      expect(a).toHaveTextContent(/受け付けました（#\d+）/);
      expect(b).toHaveTextContent('送っていません');
      expect(c).toHaveTextContent('送っていません');
    });

    it('「閉じる」は押せず、Esc (cancel) でも閉じない', async () => {
      const { dialog, finishFirst } = await startHeld(2);
      expect(dialog.getByRole('button', { name: '閉じる' })).toBeDisabled();
      const element = screen.getByRole('dialog', { name: '注文書をアップロード' });
      const cancel = new Event('cancel', { cancelable: true });
      element.dispatchEvent(cancel);
      expect(cancel.defaultPrevented).toBe(true);
      expect(element).toHaveAttribute('closedby', 'none');
      await finishFirst();
      expect(await dialog.findByText(/^2件中 2件受付/)).toBeInTheDocument();
      expect(dialog.getByRole('button', { name: '閉じる' })).toBeEnabled();
      expect(element).toHaveAttribute('closedby', 'closerequest');
    });

    it('閉じられてから届いた結果は、次に開いたダイアログに出ず、残りも送らない', async () => {
      const { user, upload, finishFirst } = await startHeld(2);
      const element = screen.getByRole('dialog', {
        name: '注文書をアップロード',
      }) as HTMLDialogElement;
      element.close();
      await finishFirst();
      const banner = screen.getByRole('banner');
      await user.click(within(banner).getByRole('button', { name: '注文書をアップロード' }));
      const reopened = within(await screen.findByRole('dialog', { name: '注文書をアップロード' }));
      expect(reopened.queryByRole('list')).not.toBeInTheDocument();
      expect(reopened.queryByText(/件受付/)).not.toBeInTheDocument();
      expect(upload).toHaveBeenCalledTimes(1);
    });
  });
  describe('ドロップ', () => {
    const zoneName = '注文書のファイル（ドロップでも追加できます）';

    it('ファイル選択の欄にファイルをドロップすると、選んだときと同じく一覧に入る', async () => {
      const { dialog } = await openUpload();
      fireEvent.drop(dialog.getByRole('group', { name: zoneName }), {
        dataTransfer: { files: [pdf('a.pdf', 1), pdf('b.pdf', 2)] },
      });
      const items = rows(dialog);
      expect(items).toHaveLength(2);
      expect(items[0]).toHaveTextContent('a.pdf');
      expect(items[1]).toHaveTextContent('待機中');
    });

    it('送信中のドロップは無視する', async () => {
      const { user, dialog, dataSource } = await openUpload();
      const first = deferred<DocumentUploadResponse>();
      const real = dataSource.uploadDocument;
      vi.spyOn(dataSource, 'uploadDocument')
        .mockImplementationOnce(() => first.promise)
        .mockImplementation(real);
      await user.upload(dialog.getByLabelText('注文書のファイル'), pdf('a.pdf', 1));
      await user.click(dialog.getByRole('button', { name: '送信' }));
      await dialog.findByText('送信中…');
      fireEvent.drop(dialog.getByRole('group', { name: zoneName }), {
        dataTransfer: { files: [pdf('x.pdf', 9)] },
      });
      expect(rows(dialog)).toHaveLength(1);
      expect(rows(dialog)[0]).toHaveTextContent('a.pdf');
      first.resolve(await real(pdf('a.pdf', 1)));
      expect(await dialog.findByText(/^1件中 1件受付/)).toBeInTheDocument();
    });
  });
  describe('レビューの指摘', () => {
    it('送信中は重複の行をリンクにせず (閉じて残りが送られなくなるため)、送り終えたらリンクにする', async () => {
      const { user, dialog, dataSource } = await openUpload();
      const third = deferred<DocumentUploadResponse>();
      const real = dataSource.uploadDocument;
      vi.spyOn(dataSource, 'uploadDocument')
        .mockImplementationOnce(real)
        .mockImplementationOnce(real)
        .mockImplementationOnce(() => third.promise)
        .mockImplementation(real);
      await user.upload(dialog.getByLabelText('注文書のファイル'), [pdf(), pdf(), pdf('c.pdf', 3)]);
      await user.click(dialog.getByRole('button', { name: '送信' }));
      await dialog.findByText('送信中…');
      const second = rows(dialog)[1];
      expect(second).toHaveTextContent('この注文書はすでに受信しています');
      expect(within(second).queryByRole('link')).not.toBeInTheDocument();
      third.resolve(await real(pdf('c.pdf', 3)));
      await dialog.findByText(/^3件中 2件受付、1件重複/);
      expect(
        within(rows(dialog)[1]).getByRole('link', { name: /の確認画面へ$/ }),
      ).toBeInTheDocument();
    });

    it('送信中もドロップ領域の dragover は既定の動き (ファイルを開く) を止める', async () => {
      const { user, dialog, dataSource } = await openUpload();
      const first = deferred<DocumentUploadResponse>();
      vi.spyOn(dataSource, 'uploadDocument').mockImplementationOnce(() => first.promise);
      await user.upload(dialog.getByLabelText('注文書のファイル'), pdf('a.pdf', 1));
      await user.click(dialog.getByRole('button', { name: '送信' }));
      await dialog.findByText('送信中…');
      const zone = dialog.getByRole('group', {
        name: '注文書のファイル（ドロップでも追加できます）',
      });
      // fireEvent は preventDefault されたら false を返す
      expect(fireEvent.dragOver(zone, { dataTransfer: { files: [], dropEffect: 'copy' } })).toBe(
        false,
      );
      expect(fireEvent.drop(zone, { dataTransfer: { files: [pdf('x.pdf', 9)] } })).toBe(false);
    });

    it('送り終えたら入力欄を空にし、同じファイルを選び直して送り直せる', async () => {
      const { user, dialog, dataSource } = await openUpload();
      const real = dataSource.uploadDocument;
      vi.spyOn(dataSource, 'uploadDocument')
        .mockRejectedValueOnce(new Error('network'))
        .mockImplementation(real);
      const input = dialog.getByLabelText<HTMLInputElement>('注文書のファイル');
      const file = pdf('a.pdf', 1);
      await user.upload(input, file);
      await user.click(dialog.getByRole('button', { name: '送信' }));
      await dialog.findByText('1件中 0件受付、0件重複、1件送れず');
      expect(input.files).toHaveLength(0);
      await user.upload(input, file);
      await user.click(dialog.getByRole('button', { name: '送信' }));
      expect(await dialog.findByText('1件中 1件受付、0件重複、0件送れず')).toBeInTheDocument();
    });

    it('閉じて開き直すと入力欄も空', async () => {
      const { user, dialog } = await openUpload();
      const input = dialog.getByLabelText<HTMLInputElement>('注文書のファイル');
      await user.upload(input, pdf('a.pdf', 1));
      await user.click(dialog.getByRole('button', { name: '閉じる' }));
      const banner = screen.getByRole('banner');
      await user.click(within(banner).getByRole('button', { name: '注文書をアップロード' }));
      expect(input.files).toHaveLength(0);
    });
  });
});
