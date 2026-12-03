import { useState, type SubmitEvent } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import type { TenantSettings } from '../shared/data/data-source';
import { SaveActions, SettingsSection, ValueList } from './SettingsSection';
import { useSaving } from './use-saving';
import { csvColumnChoices, toggleColumn } from './settings-form';

type Encoding = TenantSettings['csv_encoding'];

const encodingLabels: Record<Encoding, string> = {
  shift_jis: 'Shift_JIS',
  'utf-8-sig': 'UTF-8（BOM付き）',
};

const note = '確定した注文を出す CSV の文字コードと列です。販売管理の取り込みに合わせます。';

function CsvForm({ initial }: { initial: TenantSettings }) {
  const dataSource = useDataSource();
  const [encoding, setEncoding] = useState<Encoding>(initial.csv_encoding);
  const [columns, setColumns] = useState<readonly string[]>(initial.csv_columns);
  const { saving, saved, error, save, edited } = useSaving();

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    void save(async () => {
      // 確認の基準を上書きしないよう、最新の設定に重ねて保存する
      const latest = await dataSource.getSettings();
      await dataSource.putSettings({
        ...latest,
        csv_encoding: encoding,
        csv_columns: [...columns],
      });
    });
  }

  return (
    <form className="settings-form" onSubmit={handleSubmit}>
      <fieldset className="settings-fieldset">
        <legend>文字コード</legend>
        <div className="settings-choices">
          {(Object.keys(encodingLabels) as Encoding[]).map((value) => (
            <label key={value} className="settings-choice">
              <input
                type="radio"
                name="csv-encoding"
                value={value}
                checked={encoding === value}
                onChange={() => {
                  setEncoding(value);
                  edited();
                }}
              />
              {encodingLabels[value]}
            </label>
          ))}
        </div>
      </fieldset>
      <fieldset className="settings-fieldset">
        <legend>列</legend>
        <p className="settings-note">選んだ列を、この並びで出します。1 つ以上選びます。</p>
        <div className="settings-choices settings-columns">
          {csvColumnChoices.map((column) => (
            <label key={column} className="settings-choice">
              <input
                type="checkbox"
                checked={columns.includes(column)}
                onChange={(event) => {
                  setColumns(toggleColumn(columns, column, event.currentTarget.checked));
                  edited();
                }}
              />
              {column}
            </label>
          ))}
        </div>
      </fieldset>
      <SaveActions saved={saved} error={error} disabled={saving || columns.length === 0} />
    </form>
  );
}

/** CSV の出力 (文字コードと列)。admin は変えて保存でき、ほかの役割は見るだけ */
export function CsvSection({ initial, editable }: { initial: TenantSettings; editable: boolean }) {
  return (
    <SettingsSection title="CSVの出力" note={note}>
      {editable ? (
        <CsvForm initial={initial} />
      ) : (
        <ValueList
          items={[
            ['文字コード', encodingLabels[initial.csv_encoding]],
            ['列', initial.csv_columns.join('、')],
          ]}
        />
      )}
    </SettingsSection>
  );
}
