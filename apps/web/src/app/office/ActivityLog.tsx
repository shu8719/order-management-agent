import './SidePanel.css';

export interface ActivityLogEntry {
  readonly id: string;
  readonly at: string;
  readonly time: string;
  readonly agent: string;
  readonly message: string;
}

interface ActivityLogProps {
  /** 新しい順 */
  entries: readonly ActivityLogEntry[];
}

export function ActivityLog({ entries }: ActivityLogProps) {
  return (
    <section className="side-panel activity-log-panel" aria-labelledby="activity-log-title">
      <h2 id="activity-log-title" className="side-panel-title">
        活動ログ
      </h2>
      {entries.length > 0 ? (
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- スクロールする一覧は、キーボードで届くよう tabindex=0 が要る (axe: scrollable-region-focusable)
        <ol className="activity-log-list" aria-label="活動ログの一覧" tabIndex={0}>
          {entries.map((entry) => (
            <li key={entry.id} className="activity-log-item">
              <time className="activity-log-time" dateTime={entry.at}>
                {entry.time}
              </time>
              <span className="activity-log-agent">{entry.agent}</span>
              <span className="activity-log-message">{entry.message}</span>
            </li>
          ))}
        </ol>
      ) : (
        <p className="side-panel-empty">まだ活動はありません</p>
      )}
    </section>
  );
}
