import { useId, useState, type Ref, type SubmitEvent } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import { ForbiddenError, InvalidRowsError } from '../shared/data/data-source';
import { parseProductCsv, productCsvHeader, productInputOf } from '../shared/domain/product-csv';
import { productFieldLabels, rowErrorLines } from '../shared/domain/row-errors';
import { forbiddenMessage } from '../shared/ui/forbidden-message';

interface ProductCsvDialogProps {
  ref: Ref<HTMLDialogElement>;
  onClose: () => void;
  /** 登録が済んだ (一覧を取り直す) */
  onRegistered: () => void;
}

type Parsed = ReturnType<typeof parseProductCsv>;

const note = `1行目は見出し「${productCsvHeader.join(',')}」にします。種類は「在庫品」か「受注生産品」です。同じ品番は上書きし、CSVに無い品番はそのまま残します。`;

/** 登録を断られたときの文と、断られた行の文 (CSV の行番号付き) */
interface Failure {
  readonly text: string;
  readonly lines: readonly string[];
}

const retryText = '登録できませんでした。しばらくしてからもう一度お試しください';

// 登録を断られたときの文。行の誤り (422) は、CSV の行番号と項目ごとの文にする
function failureOf(error: unknown, parsed: Parsed): Failure {
  if (error instanceof InvalidRowsError && error.rows.length > 0) {
    const rowNoOf = (index: number) => parsed.products[index]?.rowNo ?? index + 2;
    const sent = parsed.products.map(productInputOf);
    return {
      text: '登録できませんでした。次の行を直してください',
      lines: rowErrorLines(error, productFieldLabels, sent, rowNoOf),
    };
  }
  if (error instanceof ForbiddenError) return { text: forbiddenMessage, lines: [] };
  console.error(error);
  return { text: retryText, lines: [] };
}

function FailureAlert({ failure }: { failure: Failure }) {
  return (
    <div className="master-dialog-error" role="alert">
      <p>{failure.text}</p>
      {failure.lines.length > 0 && (
        <ul>
          {failure.lines.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      )}
    </div>
  );
}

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
  // 登録を断られたときの文 (行の誤り・役割が足りないなど)
  const [failure, setFailure] = useState<Failure | null>(null);
  // 閉じたらファイルの選択も消すため、フォームを作り直す
  const [formKey, setFormKey] = useState(0);

  async function handleFile(file: File | undefined) {
    setParsed(file ? parseProductCsv(await file.text()) : null);
  }

  async function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!parsed) return;
    setSaving(true);
    setFailure(null);
    try {
      // backend は品番で入れるか更新し、CSV に無い品番は消さないので、CSV の行だけを送る
      await dataSource.putProducts(parsed.products.map(productInputOf));
      onRegistered();
      onClose();
    } catch (caught) {
      setFailure(failureOf(caught, parsed));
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
        setFailure(null);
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
        {failure && <FailureAlert failure={failure} />}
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
