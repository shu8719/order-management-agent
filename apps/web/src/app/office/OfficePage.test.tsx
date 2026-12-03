import { act, screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { orderSummary } from '../../test/order-summary';
import { renderApp } from '../../test/render-app';
import type { Activity, OrderSummary, Stats } from '../shared/data/data-source';
import { createFixtureDataSource } from '../shared/data/fixture-data-source';

const now = '2026-12-02T01:00:00Z';

const stats: Stats = {
  date: '2026-12-02',
  received: 12,
  receivedUpload: 9,
  receivedEmail: 3,
  noEditApprovalRate: 0.83,
  avgSeconds: 200,
};

const summaries: OrderSummary[] = [
  orderSummary({
    id: 'o1045',
    receiptNo: 1045,
    stage: 'intake',
    status: 'processing',
    progressText: '注文書を1件受け取りました',
    updatedAt: '2026-12-02T00:59:00Z',
  }),
  orderSummary({
    id: 'o1043',
    receiptNo: 1043,
    stage: 'extraction',
    status: 'processing',
    progressText: '2/3枚を読取中',
    updatedAt: '2026-12-02T00:58:00Z',
  }),
  orderSummary({
    id: 'o1044',
    receiptNo: 1044,
    stage: 'extraction',
    status: 'processing',
    progressText: '1/1枚を読取中',
    updatedAt: '2026-12-02T00:59:30Z',
  }),
  orderSummary({
    id: 'o1042',
    receiptNo: 1042,
    customerName: '東山製作所',
    stage: 'matching',
    status: 'needs_review',
    reviewReason: '品番の候補が2件',
    updatedAt: '2026-12-02T00:48:00Z',
  }),
  orderSummary({
    id: 'o1041',
    receiptNo: 1041,
    stage: 'reply',
    status: 'processing',
    progressText: '回答を作成中',
    updatedAt: '2026-12-02T00:57:00Z',
  }),
  orderSummary({
    id: 'o1039',
    receiptNo: 1039,
    customerName: '西川商店',
    stage: 'done',
    status: 'awaiting_approval',
    updatedAt: '2026-12-02T00:40:00Z',
  }),
];

const activity: Activity[] = [
  {
    id: 'a2',
    at: '2026-12-02T00:59:00Z',
    agentId: 'intake',
    orderId: 'o1045',
    message: '#1045 の注文書を受け取りました',
  },
  {
    id: 'a1',
    at: '2026-12-02T00:48:00Z',
    agentId: 'matching',
    orderId: 'o1042',
    message: '#1042 の品番の候補が2件で止まりました',
  },
];

function renderOffice(options: Parameters<typeof createFixtureDataSource>[0] = {}) {
  const dataSource = createFixtureDataSource({
    orderSummaries: summaries,
    stats,
    activity,
    ...options,
  });
  return { ...renderApp({ dataSource, now }), dataSource };
}

async function statsList() {
  return within(await screen.findByRole('region', { name: '本日の数字' }));
}

async function office() {
  return within(await screen.findByRole('region', { name: 'オフィス' }));
}

describe('AIオフィス: 4 つの数字', () => {
  it('本日の受信 (アップロードとメールの内訳)、無修正承認率、平均処理時間を StatsDoc から出す', async () => {
    renderOffice();
    const list = await statsList();
    expect(list.getByText('本日の受信').nextElementSibling).toHaveTextContent('12');
    expect(list.getByText('アップロード 9・メール 3')).toBeInTheDocument();
    expect(list.getByText('無修正承認率').nextElementSibling).toHaveTextContent('83%');
    expect(list.getByText('平均処理時間').nextElementSibling).toHaveTextContent('3分20秒');
    expect(list.queryByText(/FAX|自動確定/)).not.toBeInTheDocument();
  });

  it('確認待ちの件数と最長の待ち時間は、orderSummaries から計算する', async () => {
    renderOffice();
    const list = await statsList();
    expect(list.getByText('確認待ち').nextElementSibling).toHaveTextContent('2件');
    expect(list.getByText('最長 20分')).toBeInTheDocument();
  });

  it('StatsDoc が null のときは、元にした数字に — を出す', async () => {
    renderOffice({ stats: null, orderSummaries: [] });
    const list = await statsList();
    expect(list.getByText('本日の受信').nextElementSibling).toHaveTextContent('—');
    expect(list.getByText('無修正承認率').nextElementSibling).toHaveTextContent('—');
    expect(list.getByText('平均処理時間').nextElementSibling).toHaveTextContent('—');
    expect(list.getByText('確認待ち').nextElementSibling).toHaveTextContent('0件');
  });

  it('StatsDoc の値が null のときも — を出す (承認・確定がまだ無い)', async () => {
    renderOffice({ stats: { ...stats, noEditApprovalRate: null, avgSeconds: null } });
    const list = await statsList();
    expect(list.getByText('無修正承認率').nextElementSibling).toHaveTextContent('—');
    expect(list.getByText('平均処理時間').nextElementSibling).toHaveTextContent('—');
  });
});

describe('AIオフィス: 机', () => {
  it('6 つの机が、受付係・読取係・照合係・在庫係・回答係・課長の順にネイティブのボタンで並ぶ', async () => {
    renderOffice();
    const desks = (await office()).getAllByRole('button');
    const names = ['受付係', '読取係', '照合係', '在庫係', '回答係', '課長（あなた）'];
    expect(desks).toHaveLength(names.length);
    desks.forEach((desk, index) => {
      expect(desk.tagName).toBe('BUTTON');
      expect(desk).toHaveAccessibleName(new RegExp(`^${names[index]}、`));
    });
  });

  it('読み上げで、係名・状態・主な作業・ほかの件数が読める', async () => {
    renderOffice();
    const desks = await office();
    expect(
      desks.getByRole('button', { name: '照合係、確認待ち、#1042 品番の候補が2件' }),
    ).toBeInTheDocument();
    expect(
      desks.getByRole('button', { name: '読取係、作業中、#1043 2/3枚を読取中、ほか1件' }),
    ).toBeInTheDocument();
    expect(desks.getByRole('button', { name: /^在庫係、完了、/ })).toBeInTheDocument();
    expect(desks.getByRole('button', { name: /^受付係、作業中、/ })).toBeInTheDocument();
  });

  it('状態を文字でも出し、複数の注文を持つ係の吹き出しに「ほか{N}件」を出す', async () => {
    renderOffice();
    const desks = await office();
    const reader = desks.getByRole('button', { name: /^読取係/ });
    expect(within(reader).getByText('作業中')).toBeInTheDocument();
    expect(within(reader).getByText('ほか1件')).toBeInTheDocument();
    const matcher = desks.getByRole('button', { name: /^照合係/ });
    expect(within(matcher).getByText('確認待ち')).toBeInTheDocument();
  });

  it.each([
    ['approver', '課長（あなた）'],
    ['admin', '課長（あなた）'],
    ['viewer', '課長'],
  ] as const)('%s には課長の机の名前を「%s」と出す', async (role, name) => {
    renderOffice({ role });
    const desks = await office();
    expect(desks.getByRole('button', { name: new RegExp(`^${name}、`) })).toBeInTheDocument();
  });

  it('課長の机は needs_review と awaiting_approval の件数を出す', async () => {
    renderOffice();
    const manager = (await office()).getByRole('button', { name: /^課長/ });
    expect(manager).toHaveAccessibleName(
      '課長（あなた）、確認待ち、止まった注文 1件・最終承認待ち 1件',
    );
  });

  it('確認待ちの係の机を押すと、その注文の確認画面へ移る', async () => {
    const user = userEvent.setup();
    const { router } = renderOffice();
    await user.click((await office()).getByRole('button', { name: /^照合係/ }));
    expect(router.state.location.pathname).toBe('/orders/o1042/review');
  });

  it('課長の机を押すと、確認待ち (/reviews) へ移る', async () => {
    const user = userEvent.setup();
    const { router } = renderOffice();
    await user.click((await office()).getByRole('button', { name: /^課長/ }));
    expect(router.state.location.pathname).toBe('/reviews');
  });

  it('ほかの机を押すと、その係が持つ注文の一覧が開き、注文から確認画面へ移れる', async () => {
    const user = userEvent.setup();
    const { router } = renderOffice();
    await user.click((await office()).getByRole('button', { name: /^読取係/ }));
    const dialog = await screen.findByRole('dialog', { name: '読取係の注文' });
    const links = within(dialog).getAllByRole('link');
    expect(links.map((link) => link.textContent)).toEqual([
      expect.stringContaining('#1043'),
      expect.stringContaining('#1044'),
    ]);
    await user.click(within(dialog).getByRole('button', { name: '閉じる' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    await user.click((await office()).getByRole('button', { name: /^読取係/ }));
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('link', { name: /#1044/ }),
    );
    expect(router.state.location.pathname).toBe('/orders/o1044/review');
  });

  it('注文を持たない係の机を押すと、注文がないことを一覧に出す', async () => {
    const user = userEvent.setup();
    renderOffice();
    await user.click((await office()).getByRole('button', { name: /^在庫係/ }));
    const dialog = await screen.findByRole('dialog', { name: '在庫係の注文' });
    expect(within(dialog).getByText('いま持っている注文はありません')).toBeInTheDocument();
  });

  it('キーボードだけで机を選べる', async () => {
    const user = userEvent.setup();
    const { router } = renderOffice();
    const matcher = (await office()).getByRole('button', { name: /^照合係/ });
    matcher.focus();
    await user.keyboard('{Enter}');
    expect(router.state.location.pathname).toBe('/orders/o1042/review');
  });
});

describe('AIオフィス: 紙', () => {
  it('進行中の注文の紙を、その注文がいる段階の机の上に置く (awaiting_approval は課長の机)', async () => {
    renderOffice();
    const desks = await office();
    expect(within(desks.getByRole('button', { name: /^照合係/ })).getByText('#1042')).toBeVisible();
    expect(within(desks.getByRole('button', { name: /^課長/ })).getByText('#1039')).toBeVisible();
  });

  it('紙が段階を飛んで移る間も、係の状態と吹き出しは本当の値を出す', async () => {
    const { dataSource } = renderOffice();
    const desks = await office();
    vi.useFakeTimers({ toFake: ['setTimeout', 'clearTimeout'] });
    try {
      act(() => {
        dataSource.setOrderSummaries(
          summaries.map((s) =>
            s.id === 'o1043'
              ? { ...s, stage: 'reply', progressText: '回答を作成中', updatedAt: now }
              : s,
          ),
        );
      });
      // 状態はすぐに本当の値 (読取係は 1 件、回答係は 2 件)
      expect(
        desks.getByRole('button', { name: '読取係、作業中、#1044 1/1枚を読取中' }),
      ).toBeInTheDocument();
      expect(
        desks.getByRole('button', { name: /^回答係、作業中、.*ほか1件$/ }),
      ).toBeInTheDocument();
      // 紙はまず飛ばした机 (照合係) を経由する
      expect(
        within(desks.getByRole('button', { name: /^照合係/ })).getByText('#1043'),
      ).toBeVisible();
      await act(async () => {
        await vi.advanceTimersByTimeAsync(2000);
      });
      expect(
        within(desks.getByRole('button', { name: /^回答係/ })).getByText('#1043'),
      ).toBeVisible();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe('AIオフィス: 右のパネル', () => {
  it('確認待ちの注文を、注文番号・取引先・理由・待ち時間とともに待ち時間の長い順に並べる', async () => {
    renderOffice();
    const panel = within(await screen.findByRole('region', { name: '確認待ち' }));
    const items = panel.getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('#1039');
    expect(items[0]).toHaveTextContent('西川商店');
    expect(items[0]).toHaveTextContent('最終承認待ち');
    expect(items[0]).toHaveTextContent('20分');
    expect(items[1]).toHaveTextContent('#1042');
    expect(items[1]).toHaveTextContent('東山製作所');
    expect(items[1]).toHaveTextContent('品番の候補が2件');
    expect(items[1]).toHaveTextContent('12分');
  });

  it('「確認を始める」で、いちばん長く待っている注文の確認画面へ移る', async () => {
    const user = userEvent.setup();
    const { router } = renderOffice();
    const panel = within(await screen.findByRole('region', { name: '確認待ち' }));
    await user.click(panel.getByRole('link', { name: '確認を始める' }));
    expect(router.state.location.pathname).toBe('/orders/o1039/review');
  });

  it('確認待ちがなければ「確認待ちの注文はありません」を出し、「確認を始める」を出さない', async () => {
    renderOffice({ orderSummaries: [] });
    const panel = within(await screen.findByRole('region', { name: '確認待ち' }));
    expect(panel.getByText('確認待ちの注文はありません')).toBeInTheDocument();
    expect(panel.queryByRole('link', { name: '確認を始める' })).not.toBeInTheDocument();
  });

  it('活動ログを新しい順に並べる', async () => {
    renderOffice();
    const log = within(await screen.findByRole('region', { name: '活動ログ' }));
    const items = log.getAllByRole('listitem');
    expect(items[0]).toHaveTextContent('#1045 の注文書を受け取りました');
    expect(items[0]).toHaveTextContent('9:59');
    expect(items[1]).toHaveTextContent('#1042 の品番の候補が2件で止まりました');
  });
});

describe('AIオフィス: 更新', () => {
  it('入口の更新で、再読み込みなしに机・数字・パネル・ログが変わる', async () => {
    const { dataSource } = renderOffice();
    const desks = await office();
    act(() => {
      dataSource.setOrderSummaries(
        summaries.map((s) =>
          s.id === 'o1042'
            ? {
                ...s,
                stage: 'allocation',
                status: 'processing',
                progressText: '在庫を確認中',
                updatedAt: now,
              }
            : s,
        ),
      );
      dataSource.setStats({ ...stats, received: 13 });
      dataSource.addActivity({
        id: 'a3',
        at: now,
        agentId: 'matching',
        orderId: 'o1042',
        message: '#1042 を在庫係へ渡しました',
      });
    });
    expect(desks.getByRole('button', { name: /^照合係、完了、/ })).toBeInTheDocument();
    expect(desks.getByRole('button', { name: /^在庫係、作業中、#1042/ })).toBeInTheDocument();
    const list = await statsList();
    expect(list.getByText('本日の受信').nextElementSibling).toHaveTextContent('13');
    expect(list.getByText('確認待ち').nextElementSibling).toHaveTextContent('1件');
    const log = within(screen.getByRole('region', { name: '活動ログ' }));
    expect(log.getAllByRole('listitem')[0]).toHaveTextContent('#1042 を在庫係へ渡しました');
  });
});
