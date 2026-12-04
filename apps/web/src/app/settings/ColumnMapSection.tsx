import { useId, useState, type SubmitEvent } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import type { TenantSettings } from '../shared/data/data-source';
import { SaveActions, SettingsSection, ValueList } from './SettingsSection';
import { useSaving } from './use-saving';
import { columnMapFieldsOf, columnMapOf, type ColumnMapFields } from './settings-form';

const labels = {
  code: '品番の列の見出し',
  quantity: '在庫数の列の見出し',
  sheet: 'シート名（Excel のとき）',
  headerRow: '見出しの行（上から何行目）',
} as const;

const note =
  '在庫表を取り込むときに、品番と在庫数の列をどこから読むかを決めます。空のままなら、見出しの行と列を自動で探します。';

function TextField({
  label,
  value,
  type = 'text',
  onChange,
}: {
  label: string;
  value: string;
  type?: 'text' | 'number';
  onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="settings-field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        className={type === 'number' ? 'input settings-number' : 'input'}
        type={type}
        {...(type === 'number' && { inputMode: 'numeric', min: 1, step: 1 })}
        placeholder="自動で探す"
        value={value}
        onChange={(event) => onChange(event.currentTarget.value)}
      />
    </div>
  );
}

function ColumnMapForm({ initial }: { initial: TenantSettings }) {
  const dataSource = useDataSource();
  const [fields, setFields] = useState(columnMapFieldsOf(initial.inventory_column_map));
  const { saving, saved, error, save, edited } = useSaving();
  const map = columnMapOf(fields);

  function change(key: keyof ColumnMapFields) {
    return (value: string) => {
      setFields({ ...fields, [key]: value });
      edited();
    };
  }

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!map) return;
    void save(async () => {
      // ほかの設定を上書きしないよう、最新の設定に重ねて保存する
      const latest = await dataSource.getSettings();
      await dataSource.putSettings({ ...latest, inventory_column_map: map });
    });
  }

  return (
    <form className="settings-form" onSubmit={handleSubmit}>
      <TextField label={labels.code} value={fields.code} onChange={change('code')} />
      <TextField label={labels.quantity} value={fields.quantity} onChange={change('quantity')} />
      <TextField label={labels.sheet} value={fields.sheet} onChange={change('sheet')} />
      <TextField
        label={labels.headerRow}
        type="number"
        value={fields.headerRow}
        onChange={change('headerRow')}
      />
      <SaveActions saved={saved} error={error} disabled={saving || map === null} />
    </form>
  );
}

/** 在庫の取り込みの列の対応。admin は決めて保存でき、ほかの役割は見るだけ */
export function ColumnMapSection({
  initial,
  editable,
}: {
  initial: TenantSettings;
  editable: boolean;
}) {
  const fields = columnMapFieldsOf(initial.inventory_column_map);
  const shown = (value: string) => (value === '' ? '自動で探す' : value);
  return (
    <SettingsSection title="在庫の取り込みの列の対応" note={note}>
      {editable ? (
        <ColumnMapForm initial={initial} />
      ) : (
        <ValueList
          items={[
            [labels.code, shown(fields.code)],
            [labels.quantity, shown(fields.quantity)],
            [labels.sheet, shown(fields.sheet)],
            [labels.headerRow, shown(fields.headerRow)],
          ]}
        />
      )}
    </SettingsSection>
  );
}
