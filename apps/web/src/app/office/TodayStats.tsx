import type { StatItem } from './office-view';
import './TodayStats.css';

interface TodayStatsProps {
  items: readonly StatItem[];
}

/** 上段の 4 つの数字。「自動確定率」ではなく「無修正承認率」(人が修正せずに承認できた割合)。 */
export function TodayStats({ items }: TodayStatsProps) {
  return (
    <section className="today-stats" aria-labelledby="today-stats-title">
      <h2 id="today-stats-title" className="visually-hidden">
        本日の数字
      </h2>
      <dl className="today-stats-list">
        {items.map((item) => (
          <div key={item.label} className="today-stats-item" data-attention={item.attention}>
            <dt>{item.label}</dt>
            <dd className="today-stats-value">{item.value}</dd>
            <dd className="today-stats-note">{item.note}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
