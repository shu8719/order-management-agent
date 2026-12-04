import { act, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { orderSummary } from '../../test/order-summary';
import { renderApp } from '../../test/render-app';
import {
  ForbiddenError,
  InvalidEditError,
  OrderStateError,
  type DataSource,
  type OrderReview,
  type OrderSummary,
  type Role,
} from '../shared/data/data-source';
import { createFixtureDataSource } from '../shared/data/fixture-data-source';
import { orderReviewOf } from '../shared/data/live-data-source';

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

  it('せりふの横に、その係のドット絵のキャラが飾りとして出る', async () => {
    renderReview('o1042');
    const speech = await screen.findByRole('figure', { name: '照合係より' });
    const image = speech.querySelector('img');
    expect(image).not.toBeNull();
    expect(image).toHaveAttribute('alt', '');
    expect(image?.getAttribute('src')).toContain('crew-matching-portrait');
    expect(image?.getAttribute('width')).toBe('42');
    expect(image?.getAttribute('height')).toBe('84');
  });

  it('段階の進み具合の各係に、ドット絵の顔が飾りとして付く', async () => {
    renderReview('o1042');
    const progress = await screen.findByRole('list', { name: '段階の進み具合' });
    const sources = [...progress.querySelectorAll('img')].map((img) => img.getAttribute('src'));
    expect(sources).toHaveLength(5);
    expect(sources[2]).toContain('crew-matching-portrait');
    expect([...progress.querySelectorAll('img')].every((img) => img.alt === '')).toBe(true);
    // 顔 (目と口) が窓 (42×36) に入るよう、正面の絵を layout.json の faceTop・faceLeft だけずらす
    // (照合係・在庫係は 42×84 の絵を 15px 上へ、読取係は 45×90 の絵を 21px 上・2px 左へ)
    expect(progress.querySelectorAll('img')[2]).toHaveStyle({
      marginBlockStart: '-15px',
      marginInlineStart: '0px',
    });
    expect(progress.querySelectorAll('img')[3]).toHaveStyle({ marginBlockStart: '-15px' });
    expect(progress.querySelectorAll('img')[1]).toHaveStyle({
      marginBlockStart: '-21px',
      marginInlineStart: '-2px',
    });
  });

  it('SVG のキャラクター (Character) を読み込むファイルが無い', () => {
    const files = import.meta.glob('/src/app/**/*.{ts,tsx}', {
      query: '?raw',
      import: 'default',
      eager: true,
    }) as Record<string, string>;
    const users = Object.entries(files)
      .filter(([path, text]) => !path.includes('.test.') && /ui\/Character['"]/.test(text))
      .map(([path]) => path);
    expect(users).toEqual([]);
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
  it('needs_review は「承認して再開」。候補を選んでも「承認して再開」のまま', async () => {
    const user = userEvent.setup();
    renderReview('o1042');
    expect(
      await (await actions()).findByRole('button', { name: '承認して再開' }),
    ).toBeInTheDocument();
    const candidates = within(screen.getByRole('group', { name: '1行目の品番の候補' }));
    await user.click(candidates.getAllByRole('radio')[0]!);
    expect((await actions()).getByRole('button', { name: '承認して再開' })).toBeInTheDocument();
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
    await user.click((await actions()).getByRole('button', { name: '承認して再開' }));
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
    // 最終承認待ちの注文番号は回答の文面に出るので、直すと「修正して再計算」
    const button = (await actions()).getByRole('button', { name: '修正して再計算' });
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

describe('注文の確認: 本物版の在庫と回答の下書き', () => {
  // 本物版の入口が注文の詳細 (GET /orders/{id}) から作る内容で描く
  async function renderLive(edit: (detail: OrderReview['detail']) => OrderReview['detail']) {
    const fixture = createFixtureDataSource({ orderSummaries: [stopped, shortage, awaiting] });
    const base = (await fixture.getOrderReview('o1040')).detail;
    const review = orderReviewOf(edit(base));
    const dataSource: DataSource = { ...fixture, getOrderReview: async () => review };
    renderApp({ path: '/orders/o1040/review', dataSource });
    return lines();
  }

  const candidate = { name: '六角ボルト M8×30', score: 0.8 };

  it('候補のカードに、候補の在庫数とおすすめの印を出す (在庫の行が無い候補は在庫を出さない)', async () => {
    await renderLive((detail) => ({
      ...detail,
      stage: 'matching',
      lines: detail.lines.map((line) =>
        line.line_no === 1
          ? {
              ...line,
              product_id: null,
              product_code: null,
              allocated_quantity: null,
              candidates: [
                {
                  ...candidate,
                  product_id: 'p1',
                  code: 'P-1001',
                  on_hand: 1200,
                  recommended: true,
                },
                {
                  ...candidate,
                  product_id: 'p2',
                  code: 'P-1002',
                  on_hand: null,
                  recommended: false,
                },
              ],
            }
          : line,
      ),
    }));
    const radios = within(
      await screen.findByRole('group', { name: '1行目の品番の候補' }),
    ).getAllByRole('radio');
    expect(radios[0]).toHaveAccessibleName(/P-1001.*在庫 1,200.*おすすめ/);
    expect(radios[1]).toHaveAccessibleName(/P-1002/);
    expect(radios[1]).not.toHaveAccessibleName(/在庫|おすすめ/);
  });

  type Outcome = OrderReview['detail']['lines'][number]['allocation_outcome'];

  const stockOf = (onHand: number) => ({
    on_hand: onHand,
    as_of: '2026-12-02T15:00:00Z',
    provisional_others: 160,
    incoming: [{ date: '2026-12-14', quantity: 200 }],
  });

  // 1 行目の在庫係の結果を outcome にし、ほかの行は引き当て済みにした注文 (status は在庫で止まった注文のまま)
  function withFirstLine(outcome: Outcome, status?: OrderReview['detail']['status']) {
    return (detail: OrderReview['detail']): OrderReview['detail'] => ({
      ...detail,
      status: status ?? detail.status,
      lines: detail.lines.map((line) =>
        line.line_no === 1
          ? {
              ...line,
              quantity: 50,
              allocated_quantity: outcome === 'allocated' ? 50 : null,
              allocation_outcome: outcome,
              stock: stockOf(30),
              reply_date: null,
            }
          : {
              ...line,
              allocated_quantity: line.quantity,
              allocation_outcome: 'allocated',
              stock: stockOf(1200),
            },
      ),
    });
  }

  async function firstRow(edit: (detail: OrderReview['detail']) => OrderReview['detail']) {
    const table = await renderLive(edit);
    return within(table.getByRole('rowheader', { name: '1' }).closest('tr')!);
  }

  it('明細に在庫数を出し、在庫係の結果が short の明細には、入荷予定・ほかの注文の仮引当・引当 0 を出す', async () => {
    const table = await renderLive(withFirstLine('short'));
    const first = within(table.getByRole('rowheader', { name: '1' }).closest('tr')!);
    expect(first.getByText('在庫が足りません')).toBeInTheDocument();
    expect(first.getByText('在庫 30')).toBeInTheDocument();
    expect(first.getByText(/^引当/)).toHaveTextContent('引当 0 / 50');
    expect(first.getByText(/^入荷予定/)).toHaveTextContent('入荷予定 12/14・200');
    expect(first.getByText('仮引当 160')).toBeInTheDocument();
    const second = within(table.getByRole('rowheader', { name: '2' }).closest('tr')!);
    expect(second.getByText('在庫 1,200')).toBeInTheDocument();
    expect(second.queryByText(/^入荷予定/)).not.toBeInTheDocument();
    expect(second.queryByLabelText('2行目の回答納期')).not.toBeInTheDocument();
  });

  it.each<Outcome>(['short', 'no_inventory_info', 'too_late', 'no_lead_time'])(
    '在庫係の結果が %s の明細は、回答納期を入れられる',
    async (outcome) => {
      const first = await firstRow(withFirstLine(outcome));
      expect(first.getByLabelText('1行目の回答納期')).toBeInTheDocument();
      // 在庫が足りないと出すのは short だけ
      expect(first.queryByText('在庫が足りません') !== null).toBe(outcome === 'short');
      expect(first.queryByText(/^入荷予定/) !== null).toBe(outcome === 'short');
    },
  );

  it.each<Outcome>(['allocated', 'make_to_order', null])(
    '在庫係の結果が %s の明細には、回答納期の欄も「在庫が足りません」も出さない',
    async (outcome) => {
      const first = await firstRow(withFirstLine(outcome));
      expect(first.queryByLabelText('1行目の回答納期')).not.toBeInTheDocument();
      expect(first.queryByText('在庫が足りません')).not.toBeInTheDocument();
    },
  );

  it('差し戻した注文は、引当が無く在庫の行があっても、足りない明細とも回答納期の欄とも出さない', async () => {
    const first = await firstRow(withFirstLine(null, 'rejected'));
    expect(first.queryByText('在庫が足りません')).not.toBeInTheDocument();
    expect(first.queryByText(/^入荷予定/)).not.toBeInTheDocument();
    expect(first.queryByLabelText('1行目の回答納期')).not.toBeInTheDocument();
  });

  it('確定した注文は、結果が short のままでも足りない明細と出さない', async () => {
    const first = await firstRow(withFirstLine('short', 'confirmed'));
    expect(first.queryByText('在庫が足りません')).not.toBeInTheDocument();
    expect(first.queryByLabelText('1行目の回答納期')).not.toBeInTheDocument();
  });

  it('同じ品番がほかの行の候補にあっても、おすすめと在庫数はその行の候補から出す', async () => {
    const p1001 = { ...candidate, product_id: 'p1', code: 'P-1001', score: 0.9 };
    await renderLive((detail) => ({
      ...detail,
      stage: 'matching',
      lines: detail.lines.map((line) => {
        if (line.line_no === 1)
          return {
            ...line,
            product_id: null,
            product_code: null,
            allocated_quantity: null,
            allocation_outcome: null,
            candidates: [{ ...p1001, on_hand: 1200, recommended: true }],
          };
        if (line.line_no === 2)
          return {
            ...line,
            product_id: 'p1',
            product_code: 'P-1001',
            candidates: [{ ...p1001, on_hand: 1150, recommended: false }],
          };
        return line;
      }),
    }));
    const first = within(await screen.findByRole('group', { name: '1行目の品番の候補' }));
    expect(first.getByRole('radio')).toHaveAccessibleName(/P-1001.*在庫 1,200.*おすすめ/);
    const second = within(screen.getByRole('group', { name: '2行目の品番の候補' }));
    expect(second.getByRole('radio')).toHaveAccessibleName(/P-1001.*在庫 1,150/);
    expect(second.getByRole('radio')).not.toHaveAccessibleName(/おすすめ/);
  });

  it('回答係の下書き (1 行目の件名と本文) を読める', async () => {
    await renderLive((detail) => ({
      ...detail,
      stage: 'done',
      status: 'awaiting_approval',
      review_reasons: [],
      reply_draft: '件名: ご注文の受注確認とご回答\n\n架空機械株式会社 御中',
    }));
    const draft = await screen.findByRole('region', { name: '回答の下書き' });
    expect(draft).toHaveTextContent('件名: ご注文の受注確認とご回答');
    expect(draft).toHaveTextContent('架空機械株式会社 御中');
  });

  it('品番がある明細の数量が空なら、承認を止めて数量の入力を求める', async () => {
    await renderLive((detail) => ({
      ...detail,
      lines: detail.lines.map((line) =>
        line.line_no === 2 ? { ...line, quantity: null, allocation_outcome: null } : line,
      ),
    }));
    const button = (await actions()).getByRole('button', { name: '承認して再開' });
    expect(button).toBeDisabled();
    expect(button).toHaveAccessibleDescription('2行目の数量を入力してください');
  });

  it.each(['matching', 'allocation', 'reply'] as const)(
    '回答係が作り直す前 (%s) は、前の下書きが残っていても出さず、承認後に作る旨を出す',
    async (stage) => {
      await renderLive((detail) => ({
        ...detail,
        stage,
        reply_draft: '件名: 古い回答\n\n古い回答納期の本文',
      }));
      const draft = await screen.findByRole('region', { name: '回答の下書き' });
      expect(draft).toHaveTextContent('回答の下書きは、承認したあとに回答係が作ります');
      expect(draft).not.toHaveTextContent('古い回答');
    },
  );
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
