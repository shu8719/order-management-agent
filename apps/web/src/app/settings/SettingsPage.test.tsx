import { screen, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { renderApp } from '../../test/render-app';
import type { Role } from '../shared/data/data-source';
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
    expect(
      criteria.getByRole('spinbutton', { name: '数量がいつもの何倍を超えたら止める' }),
    ).toHaveValue(5);
    await user.clear(confidence);
    await user.type(confidence, '90');
    await user.click(criteria.getByRole('button', { name: '保存' }));
    expect(await criteria.findByText('保存しました')).toBeInTheDocument();
    expect((await dataSource.getSettings()).review_criteria.extraction_confidence_min).toBe(0.9);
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

describe('設定: 取引先', () => {
  it('取引先を足せる', async () => {
    const { user, dataSource } = renderSettings();
    const customers = await section('取引先');
    await user.type(await customers.findByRole('textbox', { name: '取引先の名前' }), '新町商事');
    await user.type(
      customers.getByRole('textbox', { name: '注文を受けるメールアドレス' }),
      'order@shinmachi.example.com',
    );
    await user.click(customers.getByRole('button', { name: '取引先を追加' }));
    expect(await customers.findByRole('cell', { name: '新町商事' })).toBeInTheDocument();
    expect((await dataSource.listCustomers()).map((c) => c.name)).toContain('新町商事');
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
