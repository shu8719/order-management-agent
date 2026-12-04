import { useEffect, useId, useRef, useState, type SubmitEvent } from 'react';
import { useSearchParams } from 'react-router';
import { useDataSource } from '../shared/data/data-source-context';
import type { InventoryRow } from '../shared/data/data-source';
import { permissionsOf } from '../shared/domain/permissions';
import { InventoryEditDialog } from './InventoryEditDialog';
import { InventoryImportDialog } from './InventoryImportDialog';
import { MasterTable } from './MasterTable';
import './MasterPage.css';
import { ProductCsvDialog } from './ProductCsvDialog';

// 検索のフォーム。URL の検索語が変わったら (親が key で) 作り直し、URL の値から始める
function MasterSearch({ initial, onSearch }: { initial: string; onSearch: (q: string) => void }) {
  const [q, setQ] = useState(initial);
  const id = useId();
  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    onSearch(q.trim());
  }
  return (
    <form className="master-search" role="search" aria-label="品目を探す" onSubmit={handleSubmit}>
      <div className="master-search-field">
        <label htmlFor={id}>品番・品名</label>
        <input
          id={id}
          className="input"
          type="search"
          value={q}
          onChange={(event) => setQ(event.currentTarget.value)}
        />
      </div>
      <button type="submit" className="button button-secondary">
        探す
      </button>
    </form>
  );
}

/** 一覧の読み込み。null は読み込み中、'failed' は読み込めなかった */
type InventoryLoad = readonly InventoryRow[] | null | 'failed';

const loadFailedMessage =
  '品番マスタ・在庫を読み込めませんでした。しばらくしてからもう一度お試しください';

// 一覧を取り直す。検索語と、登録・反映の回数 (version) が変わったとき
function useInventory(q: string, version: number): InventoryLoad {
  const dataSource = useDataSource();
  const [rows, setRows] = useState<InventoryLoad>(null);
  useEffect(() => {
    let active = true;
    void dataSource.listInventory(q).then(
      (result) => {
        if (active) setRows(result);
      },
      // 読み込めなければ、処理しない拒否にせず、画面にそう出す
      (error: unknown) => {
        console.error(error);
        if (active) setRows('failed');
      },
    );
    return () => {
      active = false;
    };
  }, [dataSource, q, version]);
  return rows;
}

function MasterResult({ rows, q }: { rows: InventoryLoad; q: string }) {
  if (rows === null) return <p className="master-page-empty">読み込んでいます</p>;
  if (rows === 'failed') {
    return (
      <p className="master-page-empty" role="alert">
        {loadFailedMessage}
      </p>
    );
  }
  if (rows.length === 0) {
    const text = q === '' ? '品目はまだありません' : '条件に合う品目はありません';
    return <p className="master-page-empty">{text}</p>;
  }
  return <MasterTable rows={rows} />;
}

// 品番マスタの CSV 登録のボタンと、そのダイアログ (admin のみ)
function ProductCsvOperation({ onChanged }: { onChanged: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button
        type="button"
        className="button button-secondary"
        onClick={() => ref.current?.showModal()}
      >
        品番マスタをCSVで登録
      </button>
      <ProductCsvDialog ref={ref} onClose={() => ref.current?.close()} onRegistered={onChanged} />
    </>
  );
}

// 在庫数を直すボタンと、そのダイアログ (admin のみ)
function InventoryEditOperation({
  rows,
  onChanged,
}: {
  /** 一覧に出ている品目。読み込み中・読み込めなかったときは null (押せない) */
  rows: readonly InventoryRow[] | null;
  onChanged: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button
        type="button"
        className="button button-secondary"
        disabled={rows === null}
        onClick={() => ref.current?.showModal()}
      >
        在庫数を直す
      </button>
      <InventoryEditDialog
        ref={ref}
        rows={rows ?? []}
        onClose={() => ref.current?.close()}
        onSaved={onChanged}
      />
    </>
  );
}

// 在庫の取り込みのボタンと、そのダイアログ (admin のみ)
function InventoryImportOperation({ onChanged }: { onChanged: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  return (
    <>
      <button
        type="button"
        className="button button-primary"
        onClick={() => ref.current?.showModal()}
      >
        在庫を取り込む
      </button>
      <InventoryImportDialog ref={ref} onClose={() => ref.current?.close()} onApplied={onChanged} />
    </>
  );
}

// 一覧に出ている品目 (読み込み中・読み込めなかったときは null)
function listedRows(rows: InventoryLoad): readonly InventoryRow[] | null {
  return rows === 'failed' ? null : rows;
}

// admin の操作 (品番マスタの CSV 登録・在庫数の手直し・在庫の取り込み)
function MasterOperations({
  permissions,
  rows,
  onChanged,
}: {
  permissions: ReturnType<typeof permissionsOf>;
  rows: InventoryLoad;
  onChanged: () => void;
}) {
  return (
    <div className="master-page-actions">
      {permissions.editMaster && <ProductCsvOperation onChanged={onChanged} />}
      {permissions.editMaster && (
        <InventoryEditOperation rows={listedRows(rows)} onChanged={onChanged} />
      )}
      {permissions.importInventory && <InventoryImportOperation onChanged={onChanged} />}
    </div>
  );
}

/**
 * 品番マスタ・在庫。検索語は URL の検索パラメータ (q) に持つ。
 * 品番マスタの CSV 登録・在庫数の手直し・在庫の取り込みは admin にだけ出す。
 */
export function MasterPage() {
  const dataSource = useDataSource();
  const permissions = permissionsOf(dataSource.getCurrentUser().role);
  const [params, setParams] = useSearchParams();
  const q = params.get('q') ?? '';
  const [version, setVersion] = useState(0);
  const rows = useInventory(q, version);
  const refresh = () => setVersion((v) => v + 1);

  return (
    <div className="master-page">
      <div className="master-page-toolbar">
        <MasterSearch
          key={q}
          initial={q}
          onSearch={(next) => setParams(next === '' ? {} : { q: next })}
        />
        <MasterOperations permissions={permissions} rows={rows} onChanged={refresh} />
      </div>
      <MasterResult rows={rows} q={q} />
    </div>
  );
}
