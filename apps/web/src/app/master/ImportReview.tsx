import { useId, type ActionDispatch } from 'react';
import type { ExportRecord, Product } from '../shared/data/data-source';
import type { ImportAction, ImportState } from '../shared/domain/inventory-import';
import { formatTokyoDateTime } from '../shared/time/tokyo-time';
import { formatCount, formatDiff } from './master-labels';

type Reviewing = Extract<ImportState, { step: 'review' }>;
type Dispatch = ActionDispatch<[action: ImportAction]>;

function NewCountInput({
  code,
  value,
  dispatch,
}: {
  code: string;
  value: number;
  dispatch: Dispatch;
}) {
  const id = useId();
  return (
    <>
      <label htmlFor={id} className="visually-hidden">
        {code}の新しい在庫数
      </label>
      <input
        id={id}
        className="input import-diff-input"
        type="number"
        inputMode="numeric"
        min={0}
        step={1}
        required
        value={Number.isNaN(value) ? '' : value}
        onChange={(event) => {
          const text = event.currentTarget.value;
          dispatch({
            type: 'row/changed',
            productCode: code,
            value: text === '' ? Number.NaN : Number(text),
          });
        }}
      />
    </>
  );
}

/** 品目ごとの「今の在庫数 → 新しい在庫数」。新しい在庫数は人が直せる */
function DiffTable({
  state,
  names,
  dispatch,
}: {
  state: Reviewing;
  names: ReadonlyMap<string, string>;
  dispatch: Dispatch;
}) {
  return (
    <div className="import-diff-area">
      <table className="data-table import-diff">
        <caption className="import-caption">在庫の差分</caption>
        <thead>
          <tr>
            <th scope="col">品番</th>
            <th scope="col">品名</th>
            <th scope="col">今の在庫数</th>
            <th scope="col">新しい在庫数</th>
            <th scope="col">差</th>
          </tr>
        </thead>
        <tbody>
          {state.rows.map((row) => (
            <tr
              key={row.product_code}
              className={row.unchanged ? 'import-diff-unchanged' : undefined}
            >
              <th scope="row">{row.product_code}</th>
              <td data-label="品名">{names.get(row.product_code) ?? ''}</td>
              <td data-label="今の在庫数" className="import-diff-numeric">
                {row.current === null ? 'なし' : formatCount(row.current)}
              </td>
              <td data-label="新しい在庫数">
                <NewCountInput code={row.product_code} value={row.new} dispatch={dispatch} />
              </td>
              <td data-label="差" className="import-diff-numeric">
                {row.unchanged ? '変更なし' : formatDiff(row.current, row.new)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function IssueList({
  title,
  note,
  items,
}: {
  title: string;
  note: string;
  items: readonly string[];
}) {
  const titleId = useId();
  if (items.length === 0) return null;
  return (
    <section className="import-issues" aria-labelledby={titleId}>
      <h3 id={titleId} className="import-issues-title">
        {title}（{items.length}件）
      </h3>
      <p className="import-note">{note}</p>
      <ul>
        {items.map((item) => (
          <li key={item}>{item}</li>
        ))}
      </ul>
    </section>
  );
}

function ExportChoices({
  state,
  exports,
  dispatch,
}: {
  state: Reviewing;
  exports: readonly ExportRecord[];
  dispatch: Dispatch;
}) {
  return (
    <fieldset className="import-exports">
      <legend>この在庫表に反映済みのCSV出力</legend>
      <p className="import-note">
        在庫表を数えた時点で、出荷の済んでいた出力を選びます。選んだ出力に入っていた注文の仮引当を片付けます。
      </p>
      {exports.length === 0 ? (
        <p>未反映のCSV出力はありません</p>
      ) : (
        <ul className="import-export-list">
          {exports.map((record) => (
            <li key={record.id}>
              <label>
                <input
                  type="checkbox"
                  checked={state.reflectedExportIds.includes(record.id)}
                  onChange={(event) =>
                    dispatch({
                      type: 'export/toggled',
                      exportId: record.id,
                      checked: event.currentTarget.checked,
                    })
                  }
                />
                {formatTokyoDateTime(record.created_at)} の出力（{record.order_count}件）
              </label>
            </li>
          ))}
        </ul>
      )}
    </fieldset>
  );
}

interface ImportReviewProps {
  state: Reviewing;
  products: readonly Product[];
  /** 未反映の過去の CSV 出力 */
  exports: readonly ExportRecord[];
  dispatch: Dispatch;
}

/** 差分の確認。差分・マスタにない品番・読み取れなかった行・反映済みの CSV 出力の選択を並べる */
export function ImportReview({ state, products, exports, dispatch }: ImportReviewProps) {
  const asOfId = useId();
  const names = new Map(products.map((product) => [product.code, product.name]));
  return (
    <>
      <p className="import-note">
        反映するまで、在庫も仮引当も変わりません。新しい在庫数は、反映の前に直せます。
      </p>
      <div className="import-field">
        <label htmlFor={asOfId}>在庫数の時点</label>
        <p className="import-note">
          在庫表を数えた日時です（東京時間）。はじめは今になっています。
        </p>
        <input
          id={asOfId}
          className="input"
          type="datetime-local"
          required
          value={state.asOf}
          onChange={(event) => dispatch({ type: 'asOf/changed', value: event.currentTarget.value })}
        />
      </div>
      <DiffTable state={state} names={names} dispatch={dispatch} />
      <IssueList
        title="マスタにない品番"
        note="品番マスタに無いので、反映しません。品番マスタに登録してから、取り込み直してください。"
        items={state.draft.unknown_codes}
      />
      <IssueList
        title="読み取れなかった行"
        note="品番か在庫数を読み取れなかったので、反映しません。"
        items={state.draft.unreadable_rows.map(
          (row) => `${row.row_no}行目: ${row.raw}（${row.reason}）`,
        )}
      />
      <ExportChoices state={state} exports={exports} dispatch={dispatch} />
    </>
  );
}
