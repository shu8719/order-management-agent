import { useId, useReducer, useState, type Ref, type SubmitEvent } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import type { ExportRecord, Product } from '../shared/data/data-source';
import {
  applyRequestOf,
  canApply,
  importReducer,
  initialImport,
} from '../shared/domain/inventory-import';
import { ImportConflictError } from '../shared/data/data-source';
import { importErrorMessageOf } from '../shared/ui/import-messages';
import { useNow } from '../shared/time/clock-context';
import { ImportReview } from './ImportReview';
import './InventoryImportDialog.css';

interface InventoryImportDialogProps {
  ref: Ref<HTMLDialogElement>;
  onClose: () => void;
  /** 反映が済んだ (一覧を取り直す) */
  onApplied: () => void;
}

/** 差分を出すときに、あわせて読む値 (品名と、未反映の過去の CSV 出力) */
interface Context {
  readonly products: readonly Product[];
  readonly exports: readonly ExportRecord[];
}

function SelectStep({
  busy,
  missing,
  onFile,
  onClose,
}: {
  busy: boolean;
  missing: boolean;
  onFile: (file: File | null) => void;
  onClose: () => void;
}) {
  const inputId = useId();
  const noteId = useId();
  const errorId = useId();
  return (
    <>
      <p id={noteId} className="import-note">
        CSV か
        Excel（.xlsx）の在庫表を選びます。見出しの行にある「品番」「在庫数」の列を自動で探します（見出しが違うときは、設定で列の対応を決めます）。反映するまで、在庫も仮引当も変わりません。
      </p>
      <div className="import-field">
        <label htmlFor={inputId}>在庫表のファイル（CSV・Excel）</label>
        <input
          id={inputId}
          type="file"
          accept=".csv,.xlsx,text/csv"
          aria-invalid={missing}
          aria-describedby={missing ? `${noteId} ${errorId}` : noteId}
          onChange={(event) => onFile(event.currentTarget.files?.[0] ?? null)}
        />
        {missing && (
          <p id={errorId} className="import-error">
            ファイルを選んでください
          </p>
        )}
      </div>
      <div className="modal-dialog-actions">
        <button type="button" className="button button-secondary" onClick={onClose}>
          閉じる
        </button>
        <button type="submit" className="button button-primary" disabled={busy}>
          差分を見る
        </button>
      </div>
    </>
  );
}

// 断られたときの文 (無ければ出さない)
function ImportError({ message }: { message: string }) {
  if (message === '') return null;
  return (
    <p className="import-error" role="alert">
      {message}
    </p>
  );
}

/**
 * 在庫の取り込み (admin のみ)。ファイルを選ぶ → 差分を確かめて直す → 反映する。
 * 差分は入口が作る下書きで、反映を押すまで在庫も仮引当も変わらない。
 */
export function InventoryImportDialog({ ref, onClose, onApplied }: InventoryImportDialogProps) {
  const dataSource = useDataSource();
  const now = useNow();
  const titleId = useId();
  const [state, dispatch] = useReducer(importReducer, initialImport);
  const [file, setFile] = useState<File | null>(null);
  const [missing, setMissing] = useState(false);
  const [busy, setBusy] = useState(false);
  // 断られたときの文 (ファイル・409・行の誤り・役割が足りない)
  const [error, setError] = useState('');
  const [context, setContext] = useState<Context>({ products: [], exports: [] });
  const [formKey, setFormKey] = useState(0);

  async function run(task: () => Promise<void>) {
    setBusy(true);
    setError('');
    try {
      await task();
    } catch (caught) {
      setError(importErrorMessageOf(caught));
    } finally {
      setBusy(false);
    }
  }

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (state.step === 'select') void readFile();
    if (state.step === 'review') {
      const request = applyRequestOf(state);
      void run(async () => {
        await dataSource.applyInventoryImport(state.draft.id, request);
        dispatch({ type: 'applied' });
        onApplied();
      });
    }
  }

  // 差分をやめる。下書きを取り消してから閉じる (もう反映済み・取り消し済みなら、そのまま閉じる)
  function handleCancel() {
    if (state.step !== 'review') return onClose();
    void run(async () => {
      try {
        await dataSource.discardInventoryImport(state.draft.id, state.draft.version);
      } catch (caught) {
        if (!(caught instanceof ImportConflictError)) throw caught;
      }
      onClose();
    });
  }

  async function readFile() {
    setMissing(file === null);
    if (file === null) return;
    await run(async () => {
      const [draft, products, status] = await Promise.all([
        dataSource.createInventoryImport(file),
        dataSource.listProducts(),
        dataSource.getExportStatus(),
      ]);
      setContext({
        products,
        exports: status.exports.filter((e) => e.reflected_in_import_id === null),
      });
      dispatch({ type: 'draft/received', draft, now });
    });
  }

  function reset() {
    dispatch({ type: 'cancelled' });
    setFile(null);
    setMissing(false);
    setError('');
    setFormKey((key) => key + 1);
  }

  return (
    <dialog
      ref={ref}
      className="modal-dialog import-dialog"
      aria-labelledby={titleId}
      onClose={reset}
    >
      <form key={formKey} className="modal-dialog-body" onSubmit={handleSubmit}>
        <h2 id={titleId} className="modal-dialog-title">
          在庫を取り込む
        </h2>
        <ImportError message={error} />
        {state.step === 'select' && (
          <SelectStep busy={busy} missing={missing} onFile={setFile} onClose={onClose} />
        )}
        {state.step === 'review' && (
          <>
            <ImportReview
              state={state}
              products={context.products}
              exports={context.exports}
              dispatch={dispatch}
            />
            <div className="modal-dialog-actions">
              <button
                type="button"
                className="button button-secondary"
                disabled={busy}
                onClick={handleCancel}
              >
                やめる
              </button>
              <button
                type="submit"
                className="button button-primary"
                disabled={busy || !canApply(state)}
              >
                反映
              </button>
            </div>
          </>
        )}
        {state.step === 'applied' && (
          <>
            <p className="import-applied" role="status">
              在庫に反映しました
            </p>
            <div className="modal-dialog-actions">
              <button type="button" className="button button-primary" onClick={onClose}>
                閉じる
              </button>
            </div>
          </>
        )}
      </form>
    </dialog>
  );
}
