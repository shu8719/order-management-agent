import type { ExportRecord, ExportStatus } from '../shared/data/data-source';
import { formatTokyoDateTime } from '../shared/time/tokyo-time';
import './ExportPanel.css';

interface ExportPanelProps {
  status: ExportStatus | null;
  exporting: boolean;
  onExport: () => void;
  onDownload: (id: string) => void;
}

function ExportHistory({
  exports,
  onDownload,
}: {
  exports: readonly ExportRecord[];
  onDownload: (id: string) => void;
}) {
  if (exports.length === 0) return <p className="export-panel-empty">まだ出力していません</p>;
  return (
    <ul className="export-panel-list">
      {exports.map((record) => {
        const at = formatTokyoDateTime(record.created_at);
        return (
          <li key={record.id} className="export-panel-item">
            <span>
              <time dateTime={record.created_at}>{at}</time>・{record.order_count}件
            </span>
            <button
              type="button"
              className="button button-secondary"
              onClick={() => onDownload(record.id)}
            >
              ダウンロード<span className="visually-hidden">（{at}）</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/** 確定した注文の CSV 出力と、過去の出力 (何度でもダウンロードし直せる)。approver・admin だけに出す。 */
export function ExportPanel({ status, exporting, onExport, onDownload }: ExportPanelProps) {
  const { pending, exports } = status ?? { pending: 0, exports: [] };
  return (
    <section className="export-panel" aria-labelledby="export-history-title">
      <button
        type="button"
        className="button button-primary"
        disabled={pending === 0 || exporting}
        onClick={onExport}
      >
        {/* 本物版は、まだ出していない件数を API から読めない (null) ので、件数を付けない */}
        {pending === null ? 'CSVを出力' : `CSVを出力（確定 ${pending}件）`}
      </button>
      <h2 id="export-history-title" className="export-panel-title">
        過去の出力
      </h2>
      <ExportHistory exports={exports} onDownload={onDownload} />
    </section>
  );
}
