import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderApp } from '../../test/render-app';
import {
  ForbiddenError,
  InvalidRowsError,
  InviteError,
  type Role,
} from '../shared/data/data-source';
import { createFixtureDataSource } from '../shared/data/fixture-data-source';

function renderSettings(role: Role = 'admin') {
  const dataSource = createFixtureDataSource({ role });
  return { ...renderApp({ path: '/settings', dataSource }), dataSource, user: userEvent.setup() };
}

async function section(name: string) {
  return within(await screen.findByRole('region', { name }));
}

describe('設定: 確認の基準', () => {
  it('しきい値を見て、変えて保存できる', async () => {
    const { user, dataSource } = renderSettings();
    const criteria = await section('確認の基準');
    const confidence = await criteria.findByRole('spinbutton', {
      name: '読み取りの確信度がこれより低ければ止める（%）',
    });
    expect(confidence).toHaveValue(85);
    expect(
      criteria.getByRole('spinbutton', {
        name: '品名の似ている度合いがこれより低ければ止める（%）',
      }),
    ).toHaveValue(50);
    const margin = criteria.getByRole('spinbutton', {
      name: '照合の1位と2位の差がこれより小さければ止める（%）',
    });
    expect(margin).toHaveValue(5);
    expect(
      criteria.getByRole('spinbutton', { name: '数量がいつもの何倍を超えたら止める' }),
    ).toHaveValue(5);
    await user.clear(confidence);
    await user.type(confidence, '90');
    await user.clear(margin);
    await user.type(margin, '0.7');
    await user.click(criteria.getByRole('button', { name: '保存' }));
    expect(await criteria.findByText('保存しました')).toBeInTheDocument();
    const saved = (await dataSource.getSettings()).review_criteria;
    expect(saved.extraction_confidence_min).toBe(0.9);
    expect(saved.match_margin_min).toBe(0.007);
  });

  it('役割が足りず断られたら (403)、「この操作の権限がありません」と出す', async () => {
    const fixture = createFixtureDataSource({ role: 'admin' });
    const dataSource = {
      ...fixture,
      putSettings: () => Promise.reject(new ForbiddenError()),
    };
    renderApp({ path: '/settings', dataSource });
    const user = userEvent.setup();
    const criteria = await section('確認の基準');
    await user.click(await criteria.findByRole('button', { name: '保存' }));
    expect(await criteria.findByText('この操作の権限がありません')).toBeInTheDocument();
    expect(criteria.queryByText('保存しました')).not.toBeInTheDocument();
  });

  it('API で入れた 1位と2位の差 (0.035) を丸めずに出し、ほかの基準を保存しても書き換えない', async () => {
    const dataSource = createFixtureDataSource({ role: 'admin' });
    const settings = await dataSource.getSettings();
    await dataSource.putSettings({
      ...settings,
      review_criteria: { ...settings.review_criteria, match_margin_min: 0.035 },
    });
    renderApp({ path: '/settings', dataSource });
    const user = userEvent.setup();
    const criteria = await section('確認の基準');
    const confidence = await criteria.findByRole('spinbutton', {
      name: '読み取りの確信度がこれより低ければ止める（%）',
    });
    expect(
      criteria.getByRole('spinbutton', {
        name: '照合の1位と2位の差がこれより小さければ止める（%）',
      }),
    ).toHaveValue(3.5);
    await user.clear(confidence);
    await user.type(confidence, '90');
    await user.click(criteria.getByRole('button', { name: '保存' }));
    expect(await criteria.findByText('保存しました')).toBeInTheDocument();
    const saved = (await dataSource.getSettings()).review_criteria;
    expect(saved.extraction_confidence_min).toBe(0.9);
    expect(saved.match_margin_min).toBe(0.035);
  });

  it('範囲の外の値では保存できない', async () => {
    const { user } = renderSettings();
    const criteria = await section('確認の基準');
    const confidence = await criteria.findByRole('spinbutton', {
      name: '読み取りの確信度がこれより低ければ止める（%）',
    });
    await user.clear(confidence);
    await user.type(confidence, '150');
    expect(criteria.getByRole('button', { name: '保存' })).toBeDisabled();
  });
});

describe('設定: CSV の出力', () => {
  it('文字コードと列を変えて保存できる', async () => {
    const { user, dataSource } = renderSettings();
    const csv = await section('CSVの出力');
    await user.click(await csv.findByRole('radio', { name: 'UTF-8（BOM付き）' }));
    await user.click(csv.getByRole('checkbox', { name: '単価' }));
    await user.click(csv.getByRole('checkbox', { name: '取引先' }));
    await user.click(csv.getByRole('button', { name: '保存' }));
    await csv.findByText('保存しました');
    const settings = await dataSource.getSettings();
    expect(settings.csv_encoding).toBe('utf-8-sig');
    expect(settings.csv_columns).toContain('単価');
    expect(settings.csv_columns).not.toContain('取引先');
  });
});

describe('設定: 在庫の取り込みの列の対応', () => {
  it('空なら自動で探すと書き、admin は列の見出し・シート名・見出しの行を決めて保存できる', async () => {
    const { user, dataSource } = renderSettings();
    const map = await section('在庫の取り込みの列の対応');
    expect(map.getByText(/空のままなら、見出しの行と列を自動で探します/)).toBeInTheDocument();
    await user.type(await map.findByRole('textbox', { name: '品番の列の見出し' }), '品目コード');
    await user.type(map.getByRole('textbox', { name: '在庫数の列の見出し' }), '棚卸数');
    await user.type(map.getByRole('textbox', { name: 'シート名（Excel のとき）' }), '在庫表');
    await user.type(map.getByRole('spinbutton', { name: '見出しの行（上から何行目）' }), '3');
    await user.click(map.getByRole('button', { name: '保存' }));
    await map.findByText('保存しました');
    expect((await dataSource.getSettings()).inventory_column_map).toEqual({
      code: '品目コード',
      quantity: '棚卸数',
      sheet: '在庫表',
      header_row: 3,
    });
  });

  it('欄を空にして保存すると、その項目は自動に戻る。ほかの設定は書き換えない', async () => {
    const dataSource = createFixtureDataSource({ role: 'admin' });
    const settings = await dataSource.getSettings();
    await dataSource.putSettings({
      ...settings,
      inventory_column_map: { code: '品目', header_row: 2 },
    });
    renderApp({ path: '/settings', dataSource });
    const user = userEvent.setup();
    const map = await section('在庫の取り込みの列の対応');
    const code = await map.findByRole('textbox', { name: '品番の列の見出し' });
    expect(code).toHaveValue('品目');
    await user.clear(code);
    await user.click(map.getByRole('button', { name: '保存' }));
    await map.findByText('保存しました');
    const saved = await dataSource.getSettings();
    expect(saved.inventory_column_map).toEqual({ header_row: 2 });
    expect(saved.csv_columns).toEqual(settings.csv_columns);
  });

  it('ほかの節を保存しても、列の対応を消さない', async () => {
    const dataSource = createFixtureDataSource({ role: 'admin' });
    const settings = await dataSource.getSettings();
    await dataSource.putSettings({ ...settings, inventory_column_map: { quantity: '棚卸数' } });
    renderApp({ path: '/settings', dataSource });
    const user = userEvent.setup();
    const csv = await section('CSVの出力');
    await user.click(await csv.findByRole('radio', { name: 'UTF-8（BOM付き）' }));
    await user.click(csv.getByRole('button', { name: '保存' }));
    await csv.findByText('保存しました');
    expect((await dataSource.getSettings()).inventory_column_map).toEqual({ quantity: '棚卸数' });
  });

  it('見出しの行が 1 未満では保存できない', async () => {
    const { user } = renderSettings();
    const map = await section('在庫の取り込みの列の対応');
    await user.type(
      await map.findByRole('spinbutton', { name: '見出しの行（上から何行目）' }),
      '0',
    );
    expect(map.getByRole('button', { name: '保存' })).toBeDisabled();
  });

  it('admin 以外には、決めた値を見せるだけで、欄は出さない', async () => {
    const dataSource = createFixtureDataSource({ role: 'viewer' });
    const settings = await dataSource.getSettings();
    await dataSource.putSettings({ ...settings, inventory_column_map: { code: '品目' } });
    renderApp({ path: '/settings', dataSource });
    const map = await section('在庫の取り込みの列の対応');
    expect(map.getByText('品目')).toBeInTheDocument();
    expect(map.getAllByText('自動で探す')).toHaveLength(3);
    expect(map.queryByRole('textbox')).not.toBeInTheDocument();
    expect(map.queryByRole('button', { name: '保存' })).not.toBeInTheDocument();
  });
});

describe('設定: 取引先', () => {
  it('一覧に取引先コードを出す', async () => {
    renderSettings();
    const customers = await section('取引先');
    const row = within((await customers.findByRole('cell', { name: '東山製作所' })).closest('tr')!);
    expect(row.getByRole('cell', { name: 'C001' })).toBeInTheDocument();
  });

  it('コードと名前を入れて取引先を足せる', async () => {
    const { user, dataSource } = renderSettings();
    const customers = await section('取引先');
    await user.type(await customers.findByRole('textbox', { name: '取引先コード' }), 'K-100');
    await user.type(customers.getByRole('textbox', { name: '取引先の名前' }), '新町商事');
    await user.type(
      customers.getByRole('textbox', { name: '注文を受けるメールアドレス' }),
      'order@shinmachi.example.com',
    );
    await user.click(customers.getByRole('button', { name: '取引先を追加' }));
    expect(await customers.findByRole('cell', { name: '新町商事' })).toBeInTheDocument();
    const added = (await dataSource.listCustomers()).find((c) => c.name === '新町商事');
    expect(added).toMatchObject({ code: 'K-100', email: 'order@shinmachi.example.com' });
  });

  it('サーバーが取引先を断ったら (422)、項目の文を出して足さない', async () => {
    const fixture = createFixtureDataSource({ role: 'admin' });
    const dataSource = {
      ...fixture,
      putCustomers: () =>
        Promise.reject(new InvalidRowsError([{ index: 0, field: 'email', type: 'value_error' }])),
    };
    renderApp({ path: '/settings', dataSource });
    const user = userEvent.setup();
    const customers = await section('取引先');
    await user.type(await customers.findByRole('textbox', { name: '取引先コード' }), 'K-100');
    await user.type(customers.getByRole('textbox', { name: '取引先の名前' }), '新町商事');
    await user.click(customers.getByRole('button', { name: '取引先を追加' }));
    expect(
      await customers.findByText('注文を受けるメールアドレスを受け付けられませんでした'),
    ).toBeInTheDocument();
    expect(customers.queryByText('追加しました')).not.toBeInTheDocument();
  });

  it.each([
    ['思いがけない失敗', new Error('network')],
    ['行の分からない 422', new InvalidRowsError([])],
  ])('%sなら、処理しない拒否にせず、もう一度試すよう知らせる', async (_label, failure) => {
    const fixture = createFixtureDataSource({ role: 'admin' });
    const logged = vi.spyOn(console, 'error').mockImplementation(() => undefined);
    renderApp({
      path: '/settings',
      dataSource: { ...fixture, putCustomers: () => Promise.reject(failure) },
    });
    const user = userEvent.setup();
    const customers = await section('取引先');
    await user.type(await customers.findByRole('textbox', { name: '取引先コード' }), 'K-100');
    await user.type(customers.getByRole('textbox', { name: '取引先の名前' }), '新町商事');
    await user.click(customers.getByRole('button', { name: '取引先を追加' }));
    expect(
      await customers.findByText('保存できませんでした。しばらくしてからもう一度お試しください'),
    ).toBeInTheDocument();
    logged.mockRestore();
  });

  it('取引先を足すときは、足す 1 件だけを送る (ほかの取引先は送らない)', async () => {
    const { user, dataSource } = renderSettings();
    const put = vi.spyOn(dataSource, 'putCustomers');
    const customers = await section('取引先');
    await user.type(await customers.findByRole('textbox', { name: '取引先コード' }), 'c001');
    await user.type(customers.getByRole('textbox', { name: '取引先の名前' }), '新町商事');
    await user.click(customers.getByRole('button', { name: '取引先を追加' }));
    expect(await customers.findByRole('cell', { name: '新町商事' })).toBeInTheDocument();
    expect(put).toHaveBeenCalledWith([{ code: 'c001', name: '新町商事', email: null, fax: null }]);
  });

  it('取引先コードは必須で、空のままでは足せない', async () => {
    const { user, dataSource } = renderSettings();
    const customers = await section('取引先');
    const code = await customers.findByRole('textbox', { name: '取引先コード' });
    expect(code).toBeRequired();
    await user.type(customers.getByRole('textbox', { name: '取引先の名前' }), '新町商事');
    await user.click(customers.getByRole('button', { name: '取引先を追加' }));
    expect((await dataSource.listCustomers()).map((c) => c.name)).not.toContain('新町商事');
  });

  it('一覧にあるコードは使えず、「同じコードの取引先があります」と出す', async () => {
    const { user } = renderSettings();
    const customers = await section('取引先');
    const code = await customers.findByRole('textbox', { name: '取引先コード' });
    await user.type(code, 'C001');
    expect(code).toHaveAttribute('aria-invalid', 'true');
    expect(code).toHaveAccessibleDescription('同じコードの取引先があります');
    expect(customers.getByRole('button', { name: '取引先を追加' })).toBeDisabled();
  });
});

describe('設定: 利用者', () => {
  it('役割を選んで招待できる', async () => {
    const { user } = renderSettings();
    const users = await section('利用者');
    await user.type(await users.findByRole('textbox', { name: '名前' }), '加藤 一');
    await user.type(users.getByRole('textbox', { name: 'メールアドレス' }), 'kato@example.com');
    await user.selectOptions(users.getByRole('combobox', { name: '役割' }), '受注担当');
    await user.click(users.getByRole('button', { name: '招待する' }));
    const row = within((await users.findByRole('rowheader', { name: '加藤 一' })).closest('tr')!);
    expect(row.getByText('受注担当')).toBeInTheDocument();
    expect(row.getByText('有効')).toBeInTheDocument();
  });

  it('登録済みのメールアドレスを招待すると「このメールアドレスはすでに登録されています」と出す', async () => {
    const { user } = renderSettings();
    const users = await section('利用者');
    await user.type(await users.findByRole('textbox', { name: '名前' }), '佐藤 花子');
    await user.type(users.getByRole('textbox', { name: 'メールアドレス' }), 'sato@example.com');
    await user.click(users.getByRole('button', { name: '招待する' }));
    expect(
      await users.findByText('このメールアドレスはすでに登録されています'),
    ).toBeInTheDocument();
    expect(users.queryByText('招待しました')).not.toBeInTheDocument();
  });

  it('招待のメールを送れなかったら (upstream_failure)、時間をおいて試すよう出す', async () => {
    const fixture = createFixtureDataSource({ role: 'admin' });
    const dataSource = {
      ...fixture,
      inviteUser: () => Promise.reject(new InviteError('upstream_failure')),
    };
    renderApp({ path: '/settings', dataSource });
    const user = userEvent.setup();
    const users = await section('利用者');
    await user.type(await users.findByRole('textbox', { name: '名前' }), '加藤 一');
    await user.type(users.getByRole('textbox', { name: 'メールアドレス' }), 'kato@example.com');
    await user.click(users.getByRole('button', { name: '招待する' }));
    expect(
      await users.findByText('招待を送れませんでした。しばらくしてからもう一度お試しください'),
    ).toBeInTheDocument();
  });

  it('利用者を停止できる。最後の管理者は停止できないと出す', async () => {
    const { user } = renderSettings();
    const users = await section('利用者');
    const approverRow = within(
      (await users.findByRole('rowheader', { name: '佐藤 花子' })).closest('tr')!,
    );
    await user.click(approverRow.getByRole('button', { name: '佐藤 花子を停止' }));
    expect(await approverRow.findByText('停止中')).toBeInTheDocument();
    const adminRow = within(users.getByRole('rowheader', { name: '鈴木 一郎' }).closest('tr')!);
    await user.click(adminRow.getByRole('button', { name: '鈴木 一郎を停止' }));
    expect(await users.findByText('最後の管理者は停止できません')).toBeInTheDocument();
  });
});

describe('設定: 役割による出し分け', () => {
  it.each<Role>(['approver', 'viewer'])(
    '%s は見るだけで、変更・招待・停止の操作が出ない',
    async (role) => {
      renderSettings(role);
      const criteria = await section('確認の基準');
      expect(await criteria.findByText('85%')).toBeInTheDocument();
      expect(
        criteria.getByText('照合の1位と2位の差がこれより小さければ止める（%）'),
      ).toBeInTheDocument();
      expect(criteria.getByText('5%')).toBeInTheDocument();
      expect(screen.queryByRole('button', { name: '保存' })).not.toBeInTheDocument();
      expect(screen.queryByRole('spinbutton')).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: '取引先を追加' })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: '招待する' })).not.toBeInTheDocument();
      expect(screen.queryByRole('button', { name: /を停止$/ })).not.toBeInTheDocument();
      expect(
        (await section('利用者')).getByRole('rowheader', { name: '鈴木 一郎' }),
      ).toBeInTheDocument();
    },
  );
});
