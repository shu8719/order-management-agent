import { useRef, useState } from 'react';
import { useNavigate } from 'react-router';
import { useDataSource } from '../shared/data/data-source-context';
import { useActivity, useOrderSummaries, useStats } from '../shared/data/use-subscriptions';
import {
  deriveAgentStates,
  deriveManagerState,
  type AgentId,
  type AgentState,
} from '../shared/domain/agent-state';
import { reviewQueue } from '../shared/domain/review-queue';
import { useNow } from '../shared/time/clock-context';
import { agentLabels } from '../shared/ui/agent-labels';
import { ActivityLog } from './ActivityLog';
import { AgentOrdersDialog } from './AgentOrdersDialog';
import { activityEntries, heldOrders, managerDesk, reviewItems, statItems } from './office-view';
import './OfficePage.css';
import { OfficeRoom } from './OfficeRoom';
import { ReviewQueuePanel } from './ReviewQueuePanel';
import { TodayStats } from './TodayStats';
import { useEffectiveDark } from './use-effective-dark';
import { useReviewAnnouncement } from './use-review-announcement';

const reviewPanelLimit = 50;
const activityLimit = 30;

/** AIオフィス (ホーム)。4 つの数字、ドット絵の部屋、確認待ちのパネル、活動ログ。 */
export function OfficePage() {
  const navigate = useNavigate();
  const user = useDataSource().getCurrentUser();
  const summaries = useOrderSummaries();
  const stats = useStats();
  const activity = useActivity();
  const now = useNow();
  const dark = useEffectiveDark();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [dialogAgent, setDialogAgent] = useState<AgentId>('intake');

  const agents = deriveAgentStates(summaries, now);
  const queue = reviewQueue(summaries, now);
  const announcement = useReviewAnnouncement(summaries.length > 0, queue.orders);
  const manager = managerDesk(deriveManagerState(summaries), user.role);

  // 確認待ちの係はその注文の確認画面へ移る。ほかの係は、持っている注文の一覧を開く
  function selectAgent(state: AgentState) {
    if (state.status === 'waiting' && state.primary) {
      void navigate(`/orders/${state.primary.id}/review`);
      return;
    }
    setDialogAgent(state.agent);
    dialogRef.current?.showModal();
  }

  return (
    <div className="office-page">
      <p role="status" className="visually-hidden">
        {announcement}
      </p>
      <TodayStats items={statItems(stats, queue)} />
      <div className="office-page-main">
        <section className="office-page-room" aria-labelledby="office-floor-title">
          <h2 id="office-floor-title" className="visually-hidden">
            オフィス
          </h2>
          <OfficeRoom
            agents={agents}
            manager={manager}
            onSelectAgent={selectAgent}
            onSelectManager={() => void navigate('/reviews')}
            dark={dark}
            summaries={summaries}
          />
        </section>
        <div className="office-page-side">
          <ReviewQueuePanel
            items={reviewItems(queue.orders.slice(0, reviewPanelLimit), now)}
            count={queue.count}
            hidden={Math.max(queue.count - reviewPanelLimit, 0)}
          />
          <ActivityLog entries={activityEntries(activity.slice(0, activityLimit))} />
        </div>
      </div>
      <p className="office-page-credit">
        ドット絵素材:{' '}
        <a href="/licenses/pixel-agents.txt">Pixel Agents（© 2026 Pablo De Lucca、MIT）</a>
        ・Metro City by JIK-A-4（CC0）
      </p>
      <AgentOrdersDialog
        ref={dialogRef}
        agentName={agentLabels[dialogAgent].name}
        orders={heldOrders(
          summaries,
          agents.find((state) => state.agent === dialogAgent),
        )}
        onClose={() => dialogRef.current?.close()}
      />
    </div>
  );
}
