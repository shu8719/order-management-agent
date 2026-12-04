import { useId, useState, type Ref, type SubmitEvent } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import {
  ForbiddenError,
  InvalidRowsError,
  type InventoryEdit,
  type InventoryRow,
} from '../shared/data/data-source';
import { inventoryFieldLabels, rowErrorLines } from '../shared/domain/row-errors';
import { formatMonthDay } from '../shared/time/tokyo-time';
import { forbiddenMessage } from '../shared/ui/forbidden-message';
import { formatCount } from './master-labels';

interface InventoryEditDialogProps {
  ref: Ref<HTMLDialogElement>;
  /** 一覧に出ている品目 (在庫品だけを選べる) */
  rows: readonly InventoryRow[];
  onClose: () => void;
  /** 保存が済んだ (一覧を取り直す) */
  onSaved: () => void;
}

// 保存する手直し。品目が無いか、新しい在庫数が 0 以上の整数でなければ null
function editOf(row: InventoryRow | undefined, count: string): InventoryEdit | null {
  const text = count.trim();
  if (!row || !/^\d+$/.test(text)) return null;
  return { product_id: row.product.id, on_hand: Number(text) };
}

// 保存を断られたときの文
function failureText(error: unknown, edit: InventoryEdit): string {
  if (error instanceof InvalidRowsError && error.rows.length > 0) {
    return rowErrorLines(error, inventoryFieldLabels, [edit]).join('。');
  }
  if (error instanceof ForbiddenError) return forbiddenMessage;
  console.error(error);
  return '保存できませんでした。しばらくしてからもう一度お試しください';
}

function CurrentStock({ row }: { row: InventoryRow | undefined }) {
  if (!row) return null;
  return (
    <p className="master-dialog-note">
      今の在庫数{' '}
      {row.onHand === null ? (
        'なし'
      ) : (
        <>
          {formatCount(row.onHand)}
          {row.asOf && `（${formatMonthDay(row.asOf)} 時点）`}
        </>
      )}
    </p>
  );
}

interface FieldsProps {
  stockRows: readonly InventoryRow[];
  row: InventoryRow | undefined;
  count: string;
  onChoose: (productId: string) => void;
  onCount: (count: string) => void;
}

// 新しい在庫数がその品目の仮引当の合計より少ないときの知らせ (保存は止めない)。無ければ null
function belowProvisional(row: InventoryRow | undefined, count: string): string | null {
  const text = count.trim();
  const provisional = row?.provisional ?? 0;
  if (!/^\d+$/.test(text) || Number(text) >= provisional) return null;
  return `仮引当（${formatCount(provisional)}）より少ない数です。ほかの注文に約束した分が足りなくなります。`;
}

// 品番 (在庫品) と新しい在庫数の欄
function EditFields({ stockRows, row, count, onChoose, onCount }: FieldsProps) {
  const ids = { product: useId(), count: useId(), warning: useId() };
  const warning = belowProvisional(row, count);
  if (stockRows.length === 0) {
    return <p className="master-dialog-message">一覧に在庫品がありません</p>;
  }
  return (
    <>
      <div className="master-dialog-field">
        <label htmlFor={ids.product}>品番</label>
        <select
          id={ids.product}
          className="input"
          value={row?.product.id}
          onChange={(event) => onChoose(event.currentTarget.value)}
        >
          {stockRows.map((r) => (
            <option key={r.product.id} value={r.product.id}>
              {`${r.product.code} ${r.product.name}`}
            </option>
          ))}
        </select>
      </div>
      <CurrentStock row={row} />
      <div className="master-dialog-field">
        <label htmlFor={ids.count}>新しい在庫数</label>
        <input
          id={ids.count}
          className="input"
          type="number"
          min={0}
          step={1}
          inputMode="numeric"
          required
          value={count}
          aria-describedby={warning ? ids.warning : undefined}
          onChange={(event) => onCount(event.currentTarget.value)}
        />
      </div>
      {warning && (
        <p id={ids.warning} className="master-dialog-warning">
          {warning}
        </p>
      )}
    </>
  );
}

/**
 * 在庫数を直す (admin のみ)。在庫品を選び、新しい在庫数を入れて保存する。時点は保存した今になる。
 * 仮引当と入荷予定は変わらない。新しい在庫数が仮引当より少ないときは、止めずに知らせる。
 */
export function InventoryEditDialog({ ref, rows, onClose, onSaved }: InventoryEditDialogProps) {
  const dataSource = useDataSource();
  const titleId = useId();
  const stockRows = rows.filter((row) => row.product.kind === 'stock');
  const [chosen, setChosen] = useState<string | null>(null);
  const [count, setCount] = useState('');
  const [saving, setSaving] = useState(false);
  const [failure, setFailure] = useState('');
  const row = stockRows.find((r) => r.product.id === chosen) ?? stockRows[0];
  const edit = editOf(row, count);

  async function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!edit) return;
    setSaving(true);
    setFailure('');
    try {
      await dataSource.putInventory([edit]);
      onSaved();
      onClose();
    } catch (caught) {
      setFailure(failureText(caught, edit));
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
        setCount('');
        setFailure('');
      }}
    >
      <form className="modal-dialog-body" onSubmit={(event) => void handleSubmit(event)}>
        <h2 id={titleId} className="modal-dialog-title">
          在庫数を直す
        </h2>
        <p className="master-dialog-note">
          在庫数は保存した今の時点になります。仮引当と入荷予定は変わりません。
        </p>
        <EditFields
          stockRows={stockRows}
          row={row}
          count={count}
          onChoose={setChosen}
          onCount={setCount}
        />
        {failure && (
          <p className="master-dialog-error" role="alert">
            {failure}
          </p>
        )}
        <div className="modal-dialog-actions">
          <button type="button" className="button button-secondary" onClick={onClose}>
            閉じる
          </button>
          <button type="submit" className="button button-primary" disabled={saving || !edit}>
            保存
          </button>
        </div>
      </form>
    </dialog>
  );
}
