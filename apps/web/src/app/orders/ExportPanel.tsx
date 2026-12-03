import type { ExportRecord, ExportStatus } from '../shared/data/data-source';
import { formatTokyoDateTime } from '../shared/time/tokyo-time';
import './ExportPanel.css';

interface ExportPanelProps {
  status: ExportStatus | null;
  exporting: boolean;
  /** 出力を断られたときの文 (役割が足りないなど) */
  error: string;
  onExport: () => void;
  onDownload: (record: ExportRecord) => void;
}

function ExportHistory({
  exports,
  onDownload,
}: {
  exports: readonly ExportRecord[];
  onDownload: (record: ExportRecord) => void;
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
              onClick={() => onDownload(record)}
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
export function ExportPanel({ status, exporting, error, onExport, onDownload }: ExportPanelProps) {
  const { pending, exports } = status ?? { pending: 0, exports: [] };
  return (
    <section className="export-panel" aria-labelledby="export-history-title">
      <button
        type="button"
        className="button button-primary"
        disabled={pending === 0 || exporting}
        onClick={onExport}
      >
        {`CSVを出力（確定 ${pending}件）`}
      </button>
      {error && (
        <p className="export-panel-error" role="alert">
          {error}
        </p>
      )}
      <h2 id="export-history-title" className="export-panel-title">
        過去の出力
      </h2>
      <ExportHistory exports={exports} onDownload={onDownload} />
    </section>
  );
}
