import { useId, type ReactNode } from 'react';

/** 設定の 1 つの節。見出しの名前を持つ region になる */
export function SettingsSection({
  title,
  note,
  wide = false,
  children,
}: {
  title: string;
  note?: string;
  /** 2 列に並べるとき、2 列ぶんの幅を使う (表の列が多い節) */
  wide?: boolean;
  children: ReactNode;
}) {
  const titleId = useId();
  return (
    <section className="settings-section" data-wide={wide} aria-labelledby={titleId}>
      <h2 id={titleId} className="settings-section-title">
        {title}
      </h2>
      {note && <p className="settings-note">{note}</p>}
      {children}
    </section>
  );
}

/** 見るだけの値の一覧 (admin 以外) */
export function ValueList({ items }: { items: readonly (readonly [string, string])[] }) {
  return (
    <dl className="settings-values">
      {items.map(([term, value]) => (
        <div key={term} className="settings-value">
          <dt>{term}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** 保存のボタンと、保存が済んだ知らせ・断られた知らせ */
export function SaveActions({
  saved,
  disabled,
  error = '',
  label = '保存',
  message = '保存しました',
}: {
  saved: boolean;
  disabled: boolean;
  /** 断られたときの文 (役割が足りないなど) */
  error?: string;
  label?: string;
  message?: string;
}) {
  return (
    <div className="settings-actions">
      <p className="settings-error" role="alert">
        {error}
      </p>
      <p className="settings-saved" role="status">
        {saved ? message : ''}
      </p>
      <button type="submit" className="button button-primary" disabled={disabled}>
        {label}
      </button>
    </div>
  );
}
