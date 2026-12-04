import { useId, useState, type SubmitEvent } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import type { TenantSettings } from '../shared/data/data-source';
import { SaveActions, SettingsSection, ValueList } from './SettingsSection';
import { useSaving } from './use-saving';
import { criteriaFieldsOf, criteriaOf, type CriteriaFields } from './settings-form';

const labels = {
  confidence: '読み取りの確信度がこれより低ければ止める（%）',
  similarity: '品名の似ている度合いがこれより低ければ止める（%）',
  margin: '照合の1位と2位の差がこれより小さければ止める（%）',
  ratio: '数量がいつもの何倍を超えたら止める',
} as const;

const note =
  'AI の係が、この基準に当たった注文を止めて、確認待ちにします。基準を厳しくすると、確認待ちが増えます。';

function NumberField({
  label,
  value,
  min,
  max,
  step,
  onChange,
}: {
  label: string;
  value: string;
  min: number;
  max: number;
  step: number;
  onChange: (value: string) => void;
}) {
  const id = useId();
  return (
    <div className="settings-field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        className="input settings-number"
        type="number"
        inputMode="decimal"
        required
        min={min}
        max={max}
        step={step}
        value={value}
        onChange={(event) => onChange(event.currentTarget.value)}
      />
    </div>
  );
}

function CriteriaForm({ initial }: { initial: TenantSettings }) {
  const dataSource = useDataSource();
  const [fields, setFields] = useState(criteriaFieldsOf(initial.review_criteria));
  const { saving, saved, error, save, edited } = useSaving();
  const criteria = criteriaOf(fields, initial.review_criteria);

  function change(key: keyof CriteriaFields) {
    return (value: string) => {
      setFields({ ...fields, [key]: value });
      edited();
    };
  }

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!criteria) return;
    void save(async () => {
      // CSV の設定を上書きしないよう、最新の設定に重ねて保存する
      const latest = await dataSource.getSettings();
      await dataSource.putSettings({ ...latest, review_criteria: criteria });
    });
  }

  return (
    <form className="settings-form" onSubmit={handleSubmit}>
      <NumberField
        label={labels.confidence}
        value={fields.confidence}
        min={0}
        max={100}
        step={1}
        onChange={change('confidence')}
      />
      <NumberField
        label={labels.similarity}
        value={fields.similarity}
        min={0}
        max={100}
        step={1}
        onChange={change('similarity')}
      />
      <NumberField
        label={labels.margin}
        value={fields.margin}
        min={0}
        max={100}
        step={0.1}
        onChange={change('margin')}
      />
      <NumberField
        label={labels.ratio}
        value={fields.ratio}
        min={1}
        max={100}
        step={0.5}
        onChange={change('ratio')}
      />
      <SaveActions saved={saved} error={error} disabled={saving || criteria === null} />
    </form>
  );
}

/** 確認の基準 (しきい値)。admin は変えて保存でき、ほかの役割は見るだけ */
export function CriteriaSection({
  initial,
  editable,
}: {
  initial: TenantSettings;
  editable: boolean;
}) {
  const fields = criteriaFieldsOf(initial.review_criteria);
  return (
    <SettingsSection title="確認の基準" note={note}>
      {editable ? (
        <CriteriaForm initial={initial} />
      ) : (
        <ValueList
          items={[
            [labels.confidence, `${fields.confidence}%`],
            [labels.similarity, `${fields.similarity}%`],
            [labels.margin, `${fields.margin}%`],
            [labels.ratio, `${fields.ratio}倍`],
          ]}
        />
      )}
    </SettingsSection>
  );
}
