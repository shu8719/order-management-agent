import { act, screen, waitFor, within } from '@testing-library/react';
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

describe('AIオフィス: 部屋と係の状態', () => {
  async function crew() {
    return within(await screen.findByRole('list', { name: '係の状態' }));
  }

  it('6 人が、受付係・読取係・照合係・在庫係・回答係・課長の順にリストの項目として並び、名前はネイティブのボタン', async () => {
    renderOffice();
    const items = (await crew()).getAllByRole('listitem');
    const names = ['受付係', '読取係', '照合係', '在庫係', '回答係', '課長（あなた）'];
    expect(items).toHaveLength(names.length);
    items.forEach((item, index) => {
      const button = within(item).getByRole('button');
      expect(button.tagName).toBe('BUTTON');
      expect(button).toHaveAccessibleName(names[index]!);
    });
  });

  it('各項目で、係名・状態の文字・ひとこと・ほかの件数が読める', async () => {
    renderOffice();
    const items = (await crew()).getAllByRole('listitem');
    expect(items[2]).toHaveTextContent('照合係');
    expect(within(items[2]!).getByText('確認待ち')).toBeInTheDocument();
    expect(items[2]).toHaveTextContent('#1042 品番の候補が2件');
    expect(items[1]).toHaveTextContent('読取係');
    expect(within(items[1]!).getByText('作業中')).toBeInTheDocument();
    expect(items[1]).toHaveTextContent('#1043 2/3枚を読取中');
    expect(items[1]).toHaveTextContent('ほか1件');
    expect(within(items[3]!).getByText('完了')).toBeInTheDocument();
    expect(items[0]).toHaveTextContent('#1045 注文書を1件受け取りました');
  });

  it.each([
    ['approver', '課長（あなた）'],
    ['admin', '課長（あなた）'],
    ['viewer', '課長'],
  ] as const)('%s には課長の名前を「%s」と出す', async (role, name) => {
    renderOffice({ role });
    expect((await crew()).getByRole('button', { name })).toBeInTheDocument();
  });

  it('課長は needs_review と awaiting_approval の件数を出す', async () => {
    renderOffice();
    const items = (await crew()).getAllByRole('listitem');
    expect(items[5]).toHaveTextContent('止まった注文 1件・最終承認待ち 1件');
    expect(within(items[5]!).getByText('確認待ち')).toBeInTheDocument();
  });

  it('確認待ちの係の名前を押すと、その注文の確認画面へ移る', async () => {
    const user = userEvent.setup();
    const { router } = renderOffice();
    await user.click((await crew()).getByRole('button', { name: '照合係' }));
    expect(router.state.location.pathname).toBe('/orders/o1042/review');
  });

  it('課長の名前を押すと、確認待ち (/reviews) へ移る', async () => {
    const user = userEvent.setup();
    const { router } = renderOffice();
    await user.click((await crew()).getByRole('button', { name: /^課長/ }));
    expect(router.state.location.pathname).toBe('/reviews');
  });

  it('ほかの係の名前を押すと、その係が持つ注文の一覧が開き、注文から確認画面へ移れる', async () => {
    const user = userEvent.setup();
    const { router } = renderOffice();
    await user.click((await crew()).getByRole('button', { name: '読取係' }));
    const dialog = await screen.findByRole('dialog', { name: '読取係の注文' });
    const links = within(dialog).getAllByRole('link');
    expect(links.map((link) => link.textContent)).toEqual([
      expect.stringContaining('#1043'),
      expect.stringContaining('#1044'),
    ]);
    await user.click(within(dialog).getByRole('button', { name: '閉じる' }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    await user.click((await crew()).getByRole('button', { name: '読取係' }));
    await user.click(
      within(await screen.findByRole('dialog')).getByRole('link', { name: /#1044/ }),
    );
    expect(router.state.location.pathname).toBe('/orders/o1044/review');
  });

  it('注文を持たない係の名前を押すと、注文がないことを一覧に出す', async () => {
    const user = userEvent.setup();
    renderOffice();
    await user.click((await crew()).getByRole('button', { name: '在庫係' }));
    const dialog = await screen.findByRole('dialog', { name: '在庫係の注文' });
    expect(within(dialog).getByText('いま持っている注文はありません')).toBeInTheDocument();
  });

  it('キーボードだけで係を選べる', async () => {
    const user = userEvent.setup();
    const { router } = renderOffice();
    (await crew()).getByRole('button', { name: '照合係' }).focus();
    await user.keyboard('{Enter}');
    expect(router.state.location.pathname).toBe('/orders/o1042/review');
  });
});

describe('AIオフィス: 部屋の絵はテーマの選択に従う', () => {
  const originalMatchMedia = window.matchMedia;

  function stubOsScheme(dark: boolean) {
    const listeners = new Set<() => void>();
    let matches = dark;
    window.matchMedia = ((query: string) => ({
      get matches() {
        return matches;
      },
      media: query,
      addEventListener: (_: string, listener: () => void) => listeners.add(listener),
      removeEventListener: (_: string, listener: () => void) => listeners.delete(listener),
    })) as unknown as typeof window.matchMedia;
    return (next: boolean) => {
      matches = next;
      listeners.forEach((listener) => listener());
    };
  }

  function roomArt() {
    return screen
      .getAllByRole('presentation')
      .map((image) => image.getAttribute('src') ?? '')
      .find((src) => /room-back-(day|night)/.test(src));
  }

  afterEach(() => {
    window.matchMedia = originalMatchMedia;
    localStorage.clear();
  });

  it('room art follows the theme preference: テーマ「ダーク」なら OS がライトでも夜の絵', async () => {
    stubOsScheme(false);
    localStorage.setItem('juhacchu-ai:theme', 'dark');
    renderOffice();
    await screen.findByRole('list', { name: '係の状態' });
    expect(roomArt()).toContain('room-back-night');
  });

  it('テーマ「ライト」なら OS がダークでも昼の絵', async () => {
    stubOsScheme(true);
    localStorage.setItem('juhacchu-ai:theme', 'light');
    renderOffice();
    await screen.findByRole('list', { name: '係の状態' });
    expect(roomArt()).toContain('room-back-day');
  });

  it('テーマ「OSに合わせる」なら OS に従い、OS の変化にもすぐ追従する', async () => {
    const setOsDark = stubOsScheme(false);
    renderOffice();
    await screen.findByRole('list', { name: '係の状態' });
    expect(roomArt()).toContain('room-back-day');
    act(() => setOsDark(true));
    expect(roomArt()).toContain('room-back-night');
  });
});

describe('AIオフィス: 右のパネル', () => {
  it('確認待ちの注文を、注文番号・取引先・理由・待ち時間とともに待ち時間の長い順に並べる', async () => {
    renderOffice();
    const panel = within(await screen.findByRole('region', { name: /^確認待ち/ }));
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
    const panel = within(await screen.findByRole('region', { name: /^確認待ち/ }));
    await user.click(panel.getByRole('link', { name: '確認を始める' }));
    expect(router.state.location.pathname).toBe('/orders/o1039/review');
  });

  it('確認待ちがなければ「確認待ちの注文はありません」を出し、「確認を始める」を出さない', async () => {
    renderOffice({ orderSummaries: [] });
    const panel = within(await screen.findByRole('region', { name: /^確認待ち/ }));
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
    await office();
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
    const items = within(screen.getByRole('list', { name: '係の状態' })).getAllByRole('listitem');
    expect(items[2]).toHaveTextContent('完了');
    expect(items[3]).toHaveTextContent('作業中');
    expect(items[3]).toHaveTextContent('#1042 在庫を確認中');
    const list = await statsList();
    expect(list.getByText('本日の受信').nextElementSibling).toHaveTextContent('13');
    expect(list.getByText('確認待ち').nextElementSibling).toHaveTextContent('1件');
    const log = within(screen.getByRole('region', { name: '活動ログ' }));
    expect(log.getAllByRole('listitem')[0]).toHaveTextContent('#1042 を在庫係へ渡しました');
  });
});

describe('AIオフィス: 部屋の上の紙', () => {
  const originalMatchMedia = window.matchMedia;

  function paper(receiptNo: number) {
    return document.querySelector<HTMLElement>(`[data-paper="${receiptNo}"]`);
  }

  function moveTo(
    dataSource: ReturnType<typeof createFixtureDataSource>,
    id: string,
    stage: OrderSummary['stage'],
  ) {
    act(() => {
      dataSource.setOrderSummaries(
        summaries.map((s) => (s.id === id ? { ...s, stage, updatedAt: now } : s)),
      );
    });
  }

  afterEach(() => {
    window.matchMedia = originalMatchMedia;
    localStorage.clear();
  });

  it('papers show the receipt number and are hidden from assistive technology', async () => {
    renderOffice();
    await office();
    expect(paper(1042)).toHaveTextContent('#1042');
    expect(paper(1042)?.closest('[aria-hidden="true"]')).not.toBeNull();
    expect(paper(1039)).toHaveAttribute('data-desk', 'manager');
  });

  it('同じ机の紙の山は、手前の 1 枚だけに受付番号の札が付く', async () => {
    renderOffice();
    await office();
    const pile = [paper(1043), paper(1044)];
    expect(pile.map((p) => p?.getAttribute('data-desk'))).toEqual(['extraction', 'extraction']);
    expect(pile.filter((p) => p?.textContent)).toHaveLength(1);
    expect(paper(1043)).toHaveTextContent('#1043');
  });

  it('papers move only on real stage changes in the room: 開いた直後・同じ内容の再購読では動かない', async () => {
    const { dataSource } = renderOffice();
    await office();
    expect(paper(1042)).toHaveAttribute('data-desk', 'matching');
    expect(paper(1042)).toHaveAttribute('data-travel', '0');
    act(() => dataSource.setOrderSummaries(summaries.map((s) => ({ ...s }))));
    expect(paper(1042)).toHaveAttribute('data-desk', 'matching');
    expect(paper(1042)).toHaveAttribute('data-travel', '0');
  });

  it('受け渡しで 1 回だけ、隣の机へ移る', async () => {
    const { dataSource } = renderOffice();
    await office();
    moveTo(dataSource, 'o1042', 'allocation');
    expect(paper(1042)).toHaveAttribute('data-desk', 'allocation');
    expect(paper(1042)).toHaveAttribute('data-travel', '0.75');
    expect(paper(1043)).toHaveAttribute('data-travel', '0');
  });

  it('段階を飛ぶと、飛ばした机を経由して着く', async () => {
    const { dataSource } = renderOffice();
    await office();
    moveTo(dataSource, 'o1042', 'reply');
    expect(paper(1042)).toHaveAttribute('data-desk', 'allocation');
    expect(paper(1042)).toHaveAttribute('data-travel', '0.3');
    await waitFor(() => expect(paper(1042)).toHaveAttribute('data-desk', 'reply'));
    expect(paper(1042)).toHaveAttribute('data-travel', '0.75');
  });

  it('pause stops paper travel and loops, and is remembered next time', async () => {
    const user = userEvent.setup();
    const first = renderOffice();
    await office();
    const pause = screen.getByRole('button', { name: '動きを止める' });
    expect(pause).toHaveAttribute('aria-pressed', 'false');
    expect(document.querySelector('[data-typing]')).not.toBeNull();
    await user.click(pause);
    expect(pause).toHaveAttribute('aria-pressed', 'true');
    expect(document.querySelector('[data-typing]')).toBeNull();
    moveTo(first.dataSource, 'o1042', 'reply');
    expect(paper(1042)).toHaveAttribute('data-desk', 'reply');
    expect(paper(1042)).toHaveAttribute('data-travel', '0');
    first.unmount();
    renderOffice();
    await office();
    expect(screen.getByRole('button', { name: '動きを止める' })).toHaveAttribute(
      'aria-pressed',
      'true',
    );
    expect(document.querySelector('[data-typing]')).toBeNull();
  });
});

describe('AIオフィス: 確認待ちの読み上げと素材の表記', () => {
  const extra = orderSummary({
    id: 'o1046',
    receiptNo: 1046,
    customerName: '北浜工業',
    stage: 'extraction',
    status: 'needs_review',
    reviewReason: '読み取れない文字があります',
    updatedAt: '2026-12-02T00:55:00Z',
  });

  function announcement() {
    return screen.getByRole('status');
  }

  it('announces only when the review count increases', async () => {
    const { dataSource } = renderOffice();
    await office();
    expect(announcement()).toBeEmptyDOMElement();
    act(() => dataSource.setOrderSummaries([...summaries, extra]));
    expect(announcement()).toHaveTextContent('読取係が #1046 の確認をお願いしました');
    const first = announcement().textContent;
    act(() => dataSource.setOrderSummaries(summaries));
    expect(announcement()).toHaveTextContent(first ?? '');
    act(() =>
      dataSource.setOrderSummaries([...summaries, { ...extra, id: 'o1047', receiptNo: 1047 }]),
    );
    expect(announcement()).toHaveTextContent('読取係が #1047 の確認をお願いしました');
  });

  it('changes the live region text even when the same sentence is announced twice in a row', async () => {
    const { dataSource } = renderOffice();
    await office();
    const pair = (n: number) => [
      { ...extra, id: `x${n}a`, receiptNo: 2000 + n },
      { ...extra, id: `x${n}b`, receiptNo: 3000 + n },
    ];
    act(() => dataSource.setOrderSummaries([...summaries, ...pair(1)]));
    const first = announcement().textContent ?? '';
    expect(first).toContain('確認待ちが 2 件増えました');
    act(() => dataSource.setOrderSummaries(summaries));
    act(() => dataSource.setOrderSummaries([...summaries, ...pair(2)]));
    const second = announcement().textContent ?? '';
    expect(second.replaceAll('\u200b', '')).toBe(first.replaceAll('\u200b', ''));
    expect(second).not.toBe(first);
  });

  it('does not announce what is already waiting when the screen first loads', async () => {
    renderOffice();
    await office();
    expect(screen.getByRole('status')).toBeEmptyDOMElement();
  });

  it('is a visually hidden status region', async () => {
    renderOffice();
    await office();
    expect(screen.getByRole('status')).toHaveClass('visually-hidden');
  });

  it('credits the pixel art and links to the MIT license text', async () => {
    renderOffice();
    const link = await screen.findByRole('link', {
      name: 'Pixel Agents（© 2026 Pablo De Lucca、MIT）',
    });
    expect(link).toHaveAttribute('href', '/licenses/pixel-agents.txt');
    expect(link.closest('p')).toHaveTextContent(
      'ドット絵素材: Pixel Agents（© 2026 Pablo De Lucca、MIT）・Metro City by JIK-A-4（CC0）',
    );
  });

  it('titles the review panel with the count', async () => {
    renderOffice();
    expect(await screen.findByRole('region', { name: '確認待ち 2件' })).toBeInTheDocument();
  });
});
