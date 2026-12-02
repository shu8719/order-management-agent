import type { InventoryRow } from '../shared/data/data-source';
import { formatMonthDay } from '../shared/time/tokyo-time';
import { formatYen } from '../shared/ui/order-labels';
import { formatCount, kindLabels } from './master-labels';
import './MasterTable.css';

function OnHand({ row }: { row: InventoryRow }) {
  if (row.onHand === null) return <span className="master-table-none">なし</span>;
  return (
    <span className="master-table-stock">
      <span>{formatCount(row.onHand)}</span>
      {row.asOf && (
        <span className="master-table-as-of">
          <time dateTime={row.asOf}>{formatMonthDay(row.asOf)}</time> 時点
        </span>
      )}
    </span>
  );
}

function Incoming({ incoming }: { incoming: InventoryRow['incoming'] }) {
  if (incoming.length === 0) return <span className="master-table-none">なし</span>;
  return (
    <ul className="master-table-incoming">
      {incoming.map((arrival) => (
        <li key={arrival.date}>
          <time dateTime={arrival.date}>{formatMonthDay(arrival.date)}</time>・
          {formatCount(arrival.quantity)}
        </li>
      ))}
    </ul>
  );
}

function MasterRow({ row }: { row: InventoryRow }) {
  const { product } = row;
  return (
    <tr>
      <th scope="row">{product.code}</th>
      <td data-label="品名" className="master-table-name">
        {product.name}
      </td>
      <td data-label="単位">{product.unit}</td>
      <td data-label="単価" className="master-table-numeric">
        {formatYen(product.unit_price)}
      </td>
      <td data-label="種類">{kindLabels[product.kind]}</td>
      <td data-label="製作日数" className="master-table-numeric">
        {product.lead_time_days === null ? (
          <span className="master-table-none">なし</span>
        ) : (
          `${product.lead_time_days}日`
        )}
      </td>
      <td data-label="在庫数" className="master-table-numeric">
        <OnHand row={row} />
      </td>
      <td data-label="仮引当" className="master-table-numeric">
        {row.provisional === null ? (
          <span className="master-table-none">なし</span>
        ) : (
          formatCount(row.provisional)
        )}
      </td>
      <td data-label="入荷予定">
        <Incoming incoming={row.incoming} />
      </td>
    </tr>
  );
}

/**
 * 品番マスタ・在庫の一覧。幅が足りなければ (Container Queries)、行を品目ごとのカードに積み、
 * 列の名前を各セルの data-label から出す。
 */
export function MasterTable({ rows }: { rows: readonly InventoryRow[] }) {
  return (
    <div className="master-table-area">
      <table className="data-table master-table">
        <caption className="visually-hidden">品番マスタ・在庫</caption>
        <thead>
          <tr>
            <th scope="col">品番</th>
            <th scope="col">品名</th>
            <th scope="col">単位</th>
            <th scope="col" className="master-table-numeric">
              単価
            </th>
            <th scope="col">種類</th>
            <th scope="col" className="master-table-numeric">
              製作日数
            </th>
            <th scope="col" className="master-table-numeric">
              在庫数
            </th>
            <th scope="col" className="master-table-numeric">
              仮引当
            </th>
            <th scope="col">入荷予定</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <MasterRow key={row.product.id} row={row} />
          ))}
        </tbody>
      </table>
    </div>
  );
}
