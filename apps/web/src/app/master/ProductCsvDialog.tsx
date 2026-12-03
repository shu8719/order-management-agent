import { useId, useState, type Ref, type SubmitEvent } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import { mergeProducts, parseProductCsv, productCsvHeader } from '../shared/domain/product-csv';
import { forbiddenMessageOf } from '../shared/ui/forbidden-message';

interface ProductCsvDialogProps {
  ref: Ref<HTMLDialogElement>;
  onClose: () => void;
  /** 登録が済んだ (一覧を取り直す) */
  onRegistered: () => void;
}

type Parsed = ReturnType<typeof parseProductCsv>;

const note = `1行目は見出し「${productCsvHeader.join(',')}」にします。種類は「在庫品」か「受注生産品」です。同じ品番は上書きし、CSVに無い品番はそのまま残します。`;

function ParseResult({ parsed }: { parsed: Parsed | null }) {
  if (parsed === null) return null;
  return (
    <>
      <p className="master-dialog-message">{parsed.products.length}件を登録します</p>
      {parsed.errors.length > 0 && (
        <section className="master-dialog-issues" aria-label="読めない行">
          <p>次の行は読めないので、登録しません。</p>
          <ul>
            {parsed.errors.map((error) => (
              <li key={error.rowNo}>
                {error.rowNo}行目: {error.reason}
              </li>
            ))}
          </ul>
        </section>
      )}
    </>
  );
}

/** 品番マスタの CSV 一括登録 (admin のみ)。読めた行と読めない行を出してから登録する。 */
export function ProductCsvDialog({ ref, onClose, onRegistered }: ProductCsvDialogProps) {
  const dataSource = useDataSource();
  const titleId = useId();
  const inputId = useId();
  const noteId = useId();
  const [parsed, setParsed] = useState<Parsed | null>(null);
  const [saving, setSaving] = useState(false);
  // 登録を断られたときの文 (役割が足りない・まだ使えない)
  const [error, setError] = useState('');
  // 閉じたらファイルの選択も消すため、フォームを作り直す
  const [formKey, setFormKey] = useState(0);

  async function handleFile(file: File | undefined) {
    setParsed(file ? parseProductCsv(await file.text()) : null);
  }

  async function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!parsed) return;
    setSaving(true);
    setError('');
    try {
      await dataSource.putProducts(mergeProducts(await dataSource.listProducts(), parsed.products));
      onRegistered();
      onClose();
    } catch (caught) {
      setError(forbiddenMessageOf(caught));
    } finally {
      setSaving(false);
    }
  }

  return (
    <dialog
      ref={ref}
      className="modal-dialog master-dialog"
      aria-labelledby={titleId}
      onClose={() => {
        setParsed(null);
        setError('');
        setFormKey((key) => key + 1);
      }}
    >
      <form
        key={formKey}
        className="modal-dialog-body"
        onSubmit={(event) => void handleSubmit(event)}
      >
        <h2 id={titleId} className="modal-dialog-title">
          品番マスタをCSVで登録
        </h2>
        <p id={noteId} className="master-dialog-note">
          {note}
        </p>
        <div className="master-dialog-field">
          <label htmlFor={inputId}>品番マスタのCSV</label>
          <input
            id={inputId}
            type="file"
            accept=".csv,text/csv"
            aria-describedby={noteId}
            onChange={(event) => void handleFile(event.currentTarget.files?.[0])}
          />
        </div>
        <div aria-live="polite">
          <ParseResult parsed={parsed} />
        </div>
        {error && (
          <p className="master-dialog-error" role="alert">
            {error}
          </p>
        )}
        <div className="modal-dialog-actions">
          <button type="button" className="button button-secondary" onClick={onClose}>
            閉じる
          </button>
          <button
            type="submit"
            className="button button-primary"
            disabled={saving || !parsed || parsed.products.length === 0}
          >
            登録する
          </button>
        </div>
      </form>
    </dialog>
  );
}
