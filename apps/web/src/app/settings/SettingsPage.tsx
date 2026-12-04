import { useEffect, useState } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import type { Customer, TenantSettings, User } from '../shared/data/data-source';
import { permissionsOf } from '../shared/domain/permissions';
import { ColumnMapSection } from './ColumnMapSection';
import { CriteriaSection } from './CriteriaSection';
import { CsvSection } from './CsvSection';
import { CustomersSection } from './CustomersSection';
import './SettingsPage.css';
import { UsersSection } from './UsersSection';

interface SettingsData {
  readonly settings: TenantSettings;
  readonly customers: readonly Customer[];
  readonly users: readonly User[];
}

function useSettingsData(): SettingsData | null {
  const dataSource = useDataSource();
  const [data, setData] = useState<SettingsData | null>(null);
  useEffect(() => {
    let active = true;
    void Promise.all([
      dataSource.getSettings(),
      dataSource.listCustomers(),
      dataSource.listUsers(),
    ]).then(([settings, customers, users]) => {
      if (active) setData({ settings, customers, users });
    });
    return () => {
      active = false;
    };
  }, [dataSource]);
  return data;
}

/**
 * 設定。確認の基準、CSV の出力、在庫の取り込みの列の対応、取引先、利用者。
 * admin 以外には、変更・追加・招待・停止の操作を出さず、見るだけにする。
 */
export function SettingsPage() {
  const dataSource = useDataSource();
  const { editSettings, manageUsers } = permissionsOf(dataSource.getCurrentUser().role);
  const data = useSettingsData();
  if (data === null) return <p className="settings-loading">読み込んでいます</p>;
  return (
    <div className="settings-page">
      {!editSettings && <p className="settings-page-note">設定を変えられるのは管理者だけです。</p>}
      <div className="settings-page-layout">
        <CriteriaSection initial={data.settings} editable={editSettings} />
        <CsvSection initial={data.settings} editable={editSettings} />
        <ColumnMapSection initial={data.settings} editable={editSettings} />
        <CustomersSection initial={data.customers} editable={editSettings} />
        <UsersSection initial={data.users} editable={manageUsers} />
      </div>
    </div>
  );
}
