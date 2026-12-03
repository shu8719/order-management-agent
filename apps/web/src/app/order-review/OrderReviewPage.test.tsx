import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { orderSummary } from '../../test/order-summary';
import { renderApp } from '../../test/render-app';
import {
  ForbiddenError,
  InvalidEditError,
  OrderStateError,
  type DataSource,
  type OrderSummary,
  type Role,
} from '../shared/data/data-source';
import { createFixtureDataSource } from '../shared/data/fixture-data-source';

const stopped = orderSummary({
  id: 'o1042',
  receiptNo: 1042,
  customerName: '東山製作所',
  stage: 'matching',
  status: 'needs_review',
  lineCount: 3,
  version: 3,
  receivedAt: '2026-12-02T00:12:00Z',
});
const shortage = orderSummary({
  id: 'o1040',
  receiptNo: 1040,
  customerName: '西川商店',
  stage: 'allocation',
  status: 'needs_review',
  lineCount: 3,
  version: 2,
});
const awaiting = orderSummary({
  id: 'o1039',
  receiptNo: 1039,
  customerName: '北浜工業',
  stage: 'done',
  status: 'awaiting_approval',
  lineCount: 2,
  version: 5,
});
const failed = orderSummary({
  id: 'o1029',
  receiptNo: 1029,
  stage: 'extraction',
  status: 'failed',
  version: 2,
});

function renderReview(
  id: string,
  role: Role = 'approver',
  orders: OrderSummary[] = [stopped, shortage, awaiting, failed],
) {
  const dataSource = createFixtureDataSource({ role, orderSummaries: orders });
  return { ...renderApp({ path: `/orders/${id}/review`, dataSource }), dataSource };
}

async function lines() {
  return within(await screen.findByRole('table', { name: '明細' }));
}

async function actions() {
  return within(await screen.findByRole('region', { name: '操作' }));
}

describe('注文の確認: 内容', () => {
  it('/orders/:id/review を直接開くと、その注文の取引先・注文番号・希望納期・受信日時と確信度が出る', async () => {
    renderReview('o1042');
    expect(
      await screen.findByRole('heading', { level: 2, name: '注文 #1042' }),
    ).toBeInTheDocument();
    const header = within(screen.getByRole('group', { name: '注文の項目' }));
    expect(header.getByRole('combobox', { name: '取引先' })).toHaveDisplayValue('東山製作所');
    expect(header.getByRole('textbox', { name: '注文番号' })).toHaveValue('PO-1042');
    expect(header.getByLabelText('希望納期')).toHaveValue('2026-12-10');
    expect(header.getByText('12/2 9:12')).toBeInTheDocument();
    expect(header.getByText('確信度 97%')).toBeInTheDocument();
    expect(header.getByText('確信度 74%')).toBeInTheDocument();
  });

  it('知らない注文は「注文が見つかりません」と出す', async () => {
    renderReview('nope');
    expect(await screen.findByText('注文が見つかりません')).toBeInTheDocument();
  });

  it('段階の進み具合を、色だけでなく文字でも読める', async () => {
    renderReview('o1042');
    const progress = within(await screen.findByRole('list', { name: '段階の進み具合' }));
    expect(progress.getAllByRole('listitem').map((item) => item.textContent)).toEqual([
      '受付係：終わった',
      '読取係：終わった',
      '照合係：止まっている',
      '在庫係：まだ',
      '回答係：まだ',
    ]);
  });

  it('止まった理由を、係のせりふとして「照合係より」とともに 2 文まで出す', async () => {
    renderReview('o1042');
    const speech = await screen.findByRole('figure', { name: '照合係より' });
    expect(within(speech).getByText('照合係より')).toBeInTheDocument();
    expect(
      within(speech).getByText(
        '1行目の品番欄が空いていたので、品名から2件に絞りました。手書きのメモ「半ねじ」と過去の注文から、1つ目をおすすめします。',
      ),
    ).toBeInTheDocument();
  });

  it('理由が複数あるときは 1 つ目だけをせりふにし、残りは表の行で示す', async () => {
    renderReview('o1040');
    const speech = await screen.findByRole('figure', { name: '在庫係より' });
    expect(speech).toHaveTextContent('1行目の在庫が160本足りません。');
    expect(speech).not.toHaveTextContent('3行目');
    const table = await lines();
    expect(table.getByText('3行目の数量の読み取りの確信度が低めです。')).toBeInTheDocument();
  });

  it('確認が必要な行を強調し、原本の側にも行番号で示す', async () => {
    renderReview('o1042');
    const table = await lines();
    expect(table.getAllByRole('row')[1]).toHaveAttribute('data-issue', 'unmatched');
    expect(screen.getByText('確認が必要な行: 1行目')).toBeInTheDocument();
  });

  it('回答の下書きがまだ無いときは、承認後に作る旨を出す', async () => {
    renderReview('o1042');
    expect(
      await screen.findByText('回答の下書きは、承認したあとに回答係が作ります'),
    ).toBeInTheDocument();
  });

  it('最終承認待ちの注文は回答の下書きを読める', async () => {
    renderReview('o1039');
    const draft = await screen.findByRole('region', { name: '回答の下書き' });
    expect(draft).toHaveTextContent('北浜工業 御中');
  });

  it('原本のページ画像と、ページ送り・拡大がある', async () => {
    const user = userEvent.setup();
    renderReview('o1042');
    const original = within(await screen.findByRole('region', { name: '原本' }));
    expect(original.getByRole('img', { name: '#1042 の原本 1ページ目' })).toBeInTheDocument();
    expect(original.getByText('1 / 1 ページ')).toBeInTheDocument();
    expect(original.getByRole('button', { name: '前のページ' })).toBeDisabled();
    await user.click(original.getByRole('button', { name: '拡大' }));
    expect(
      await screen.findByRole('dialog', { name: '#1042 の原本 1ページ目' }),
    ).toBeInTheDocument();
  });
});

describe('注文の確認: 候補のカード', () => {
  it('品番が決まらない行は、候補をラジオボタンで選べ、推奨の候補に「おすすめ」が付く', async () => {
    renderReview('o1042');
    const candidates = within(await screen.findByRole('group', { name: '1行目の品番の候補' }));
    const radios = candidates.getAllByRole('radio');
    expect(radios).toHaveLength(2);
    expect(radios[0]).toHaveAccessibleName(/HB-M8-30.*半ねじ.*在庫 1,200.*おすすめ/);
    expect(radios[1]).toHaveAccessibleName(/HB-M8-30F.*全ねじ.*在庫 300/);
    expect(radios[1]).not.toHaveAccessibleName(/おすすめ/);
  });

  it('キーボードの矢印だけで候補を選べる', async () => {
    const user = userEvent.setup();
    renderReview('o1042');
    const candidates = within(await screen.findByRole('group', { name: '1行目の品番の候補' }));
    const [first, second] = candidates.getAllByRole('radio');
    first!.focus();
    await user.keyboard('{ArrowDown}');
    expect(second).toBeChecked();
    await user.keyboard('{ArrowUp}');
    expect(first).toBeChecked();
  });
});

describe('注文の確認: 承認のボタン (docs/prd.md の 6 マス)', () => {
  it('needs_review は「承認して再開」。品番の決まっていない行で候補を選ぶと「修正して再計算」', async () => {
    const user = userEvent.setup();
    renderReview('o1042');
    expect(
      await (await actions()).findByRole('button', { name: '承認して再開' }),
    ).toBeInTheDocument();
    const candidates = within(screen.getByRole('group', { name: '1行目の品番の候補' }));
    await user.click(candidates.getAllByRole('radio')[0]!);
    expect((await actions()).getByRole('button', { name: '修正して再計算' })).toBeInTheDocument();
  });

  it('needs_review で数量を直すと「修正して再計算」', async () => {
    const user = userEvent.setup();
    renderReview('o1042');
    const quantity = (await lines()).getByRole('spinbutton', { name: '2行目の数量' });
    await user.clear(quantity);
    await user.type(quantity, '300');
    expect((await actions()).getByRole('button', { name: '修正して再計算' })).toBeInTheDocument();
  });

  it('awaiting_approval は「承認」、品名の表記だけを直すと「{N}行目を修正して承認」', async () => {
    const user = userEvent.setup();
    renderReview('o1039');
    expect(await (await actions()).findByRole('button', { name: '承認' })).toBeInTheDocument();
    const name = (await lines()).getByRole('textbox', { name: '2行目の品名' });
    await user.type(name, '（黒）');
    expect(
      (await actions()).getByRole('button', { name: '2行目を修正して承認' }),
    ).toBeInTheDocument();
  });

  it('awaiting_approval で取引先を直すと「修正して再計算」', async () => {
    const user = userEvent.setup();
    renderReview('o1039');
    await user.selectOptions(await screen.findByRole('combobox', { name: '取引先' }), '西川商店');
    expect((await actions()).getByRole('button', { name: '修正して再計算' })).toBeInTheDocument();
  });

  it('承認すると結果を知らせ、最新の内容を表示し直す', async () => {
    const user = userEvent.setup();
    const { dataSource } = renderReview('o1042');
    const candidates = within(await screen.findByRole('group', { name: '1行目の品番の候補' }));
    await user.click(candidates.getAllByRole('radio')[0]!);
    await user.click((await actions()).getByRole('button', { name: '修正して再計算' }));
    expect(await screen.findByText('承認しました。次の段階から再開します')).toBeInTheDocument();
    expect(dataSource.getOrderSummaries()[0]).toMatchObject({
      stage: 'allocation',
      status: 'processing',
    });
    await screen.findByText('承認しました。次の段階から再開します');
    const firstLine = (await lines()).getAllByRole('row')[1]!;
    expect(await within(firstLine).findByText('HB-M8-30')).toBeInTheDocument();
  });
});

describe('注文の確認: 版番号の衝突', () => {
  it('ほかの担当者が先に更新していたら「ほかの担当者が先に更新しました」と出し、最新の内容に表示し直す', async () => {
    const user = userEvent.setup();
    const { dataSource } = renderReview('o1039');
    const button = await (await actions()).findByRole('button', { name: '承認' });
    act(() => {
      dataSource.setOrderSummaries(
        dataSource
          .getOrderSummaries()
          .map((s) => (s.id === 'o1039' ? { ...s, version: 6, customerName: '中央機工' } : s)),
      );
    });
    await user.click(button);
    expect(await screen.findByText('ほかの担当者が先に更新しました')).toBeInTheDocument();
    expect(await screen.findByRole('combobox', { name: '取引先' })).toHaveDisplayValue('中央機工');
    await user.click((await actions()).getByRole('button', { name: '承認' }));
    expect(await screen.findByText('承認しました。確定しました')).toBeInTheDocument();
  });
});

describe('注文の確認: 空にした項目', () => {
  it('値のあった数量を空にすると、承認を止めて「2行目の数量を入力してください」と出す', async () => {
    const user = userEvent.setup();
    renderReview('o1039');
    const quantity = (await lines()).getByRole('spinbutton', { name: '2行目の数量' });
    await user.clear(quantity);
    const button = (await actions()).getByRole('button', { name: '修正して再計算' });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription('2行目の数量を入力してください');
    // ボタンが押せなくなった理由を、読み上げで知らせる
    expect((await actions()).getByRole('status')).toHaveTextContent(
      '2行目の数量を入力してください',
    );
    await user.type(quantity, '50');
    expect(button).toBeEnabled();
    expect(button).not.toHaveAccessibleDescription();
  });

  it('注文番号を空にしても承認を止める', async () => {
    const user = userEvent.setup();
    renderReview('o1039');
    await user.clear(await screen.findByRole('textbox', { name: '注文番号' }));
    const button = (await actions()).getByRole('button', { name: '修正して承認' });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription('注文番号を入力してください');
  });
});

describe('注文の確認: 断られたとき', () => {
  function renderFailing(id: string, patch: Partial<DataSource>) {
    const fixture = createFixtureDataSource({ orderSummaries: [stopped, awaiting, failed] });
    renderApp({ path: `/orders/${id}/review`, dataSource: { ...fixture, ...patch } });
  }

  it('役割が足りない (403) と「この操作の権限がありません」と出す', async () => {
    const user = userEvent.setup();
    renderFailing('o1039', {
      approveOrder: () => Promise.reject(new ForbiddenError()),
    });
    await user.click(await (await actions()).findByRole('button', { name: '承認' }));
    expect(await screen.findByText('この操作の権限がありません')).toBeInTheDocument();
  });

  it('直した内容をサーバーが受け付けない (422) と、入力を確かめるよう知らせる', async () => {
    const user = userEvent.setup();
    renderFailing('o1039', {
      approveOrder: () => Promise.reject(new InvalidEditError()),
    });
    await user.click(await (await actions()).findByRole('button', { name: '承認' }));
    expect(
      await screen.findByText(
        '直した内容を受け付けられませんでした。空の欄がないか確かめてください',
      ),
    ).toBeInTheDocument();
  });

  it('注文がもう操作できない状態 (409 invalid_state) なら、そう知らせて最新の内容を読み直す', async () => {
    const user = userEvent.setup();
    renderFailing('o1029', {
      retryOrder: () => Promise.reject(new OrderStateError()),
    });
    await user.click(await (await actions()).findByRole('button', { name: '再実行' }));
    expect(await screen.findByText('この注文は今の状態では操作できません')).toBeInTheDocument();
  });
});

describe('注文の確認: 差し戻し', () => {
  it('理由がなければ「差し戻す」を押せず、理由の欄を離れると aria-invalid で知らせる', async () => {
    const user = userEvent.setup();
    renderReview('o1042');
    const panel = await actions();
    const reason = panel.getByRole('textbox', { name: '差し戻す理由' });
    expect(panel.getByRole('button', { name: '差し戻す' })).toBeDisabled();
    await user.click(reason);
    await user.tab();
    expect(reason).toHaveAttribute('aria-invalid', 'true');
    expect(reason).toHaveAccessibleDescription('差し戻す理由を入力してください');
    await user.type(reason, '取引先に確認します');
    expect(reason).toHaveAttribute('aria-invalid', 'false');
    await user.click(panel.getByRole('button', { name: '差し戻す' }));
    expect(await screen.findByText('差し戻しました')).toBeInTheDocument();
    // 差し戻したあとは操作が無いので、操作の領域を出さない
    await waitFor(() =>
      expect(screen.queryByRole('region', { name: '操作' })).not.toBeInTheDocument(),
    );
  });
});

describe('注文の確認: 在庫が足りない明細', () => {
  it('入荷予定とその品目の仮引当を並べ、回答納期を入れられる', async () => {
    const user = userEvent.setup();
    renderReview('o1040');
    const table = await lines();
    expect(table.getAllByText(/^入荷予定/)).toHaveLength(2);
    expect(table.getByText('仮引当 120')).toBeInTheDocument();
    await user.type(table.getByLabelText('1行目の回答納期'), '2026-12-20');
    expect((await actions()).getByRole('button', { name: '承認して再開' })).toBeInTheDocument();
  });
});

describe('注文の確認: 失敗した注文と役割', () => {
  it.each(['approver', 'admin'] as const)(
    '%s には失敗の理由と「再実行」が出て、押すと再実行する',
    async (role) => {
      const user = userEvent.setup();
      const { dataSource } = renderReview('o1029', role);
      expect(await screen.findByText(/文字を読み取れませんでした/)).toBeInTheDocument();
      await user.click((await actions()).getByRole('button', { name: '再実行' }));
      expect(await screen.findByText('再実行しました')).toBeInTheDocument();
      expect(dataSource.getOrderSummaries()[3]?.status).toBe('processing');
    },
  );

  it('失敗した注文は、再実行のほかに差し戻せる (理由を入れて「差し戻す」)', async () => {
    const user = userEvent.setup();
    const { dataSource } = renderReview('o1029');
    const panel = await actions();
    expect(panel.getByRole('button', { name: '再実行' })).toBeInTheDocument();
    await user.type(
      panel.getByRole('textbox', { name: '差し戻す理由' }),
      '取引先に送り直してもらいます',
    );
    await user.click(panel.getByRole('button', { name: '差し戻す' }));
    expect(await screen.findByText('差し戻しました')).toBeInTheDocument();
    expect(dataSource.getOrderSummaries()[3]?.status).toBe('rejected');
  });

  it('viewer には「再実行」を出さない', async () => {
    renderReview('o1029', 'viewer');
    expect(await screen.findByText(/文字を読み取れませんでした/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: '再実行' })).not.toBeInTheDocument();
  });

  it('viewer には差し戻し・承認・修正の操作を出さない (見るだけ)', async () => {
    renderReview('o1042', 'viewer');
    await screen.findByRole('heading', { level: 2, name: '注文 #1042' });
    const main = within(screen.getByRole('main'));
    expect(main.queryByRole('region', { name: '操作' })).not.toBeInTheDocument();
    expect(main.queryByRole('radio')).not.toBeInTheDocument();
    expect(main.queryByRole('spinbutton')).not.toBeInTheDocument();
    expect(main.queryByRole('textbox')).not.toBeInTheDocument();
    expect(main.queryByRole('combobox', { name: '取引先' })).not.toBeInTheDocument();
  });
});
