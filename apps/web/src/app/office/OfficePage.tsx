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
import { Desk } from './Desk';
import {
  activityEntries,
  heldOrders,
  managerDesk,
  reviewItems,
  statItems,
  workerDesk,
} from './office-view';
import './OfficePage.css';
import { visiblePapers } from './paper-plan';
import { ReviewQueuePanel } from './ReviewQueuePanel';
import { TodayStats } from './TodayStats';
import { usePaperPlacements } from './use-paper-placements';

const reviewPanelLimit = 5;
const activityLimit = 8;

/** AIオフィス (ホーム)。4 つの数字、オフィスの机、確認待ちのパネル、活動ログ。 */
export function OfficePage() {
  const navigate = useNavigate();
  const user = useDataSource().getCurrentUser();
  const summaries = useOrderSummaries();
  const stats = useStats();
  const activity = useActivity();
  const now = useNow();
  const placements = usePaperPlacements(summaries);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [dialogAgent, setDialogAgent] = useState<AgentId>('intake');

  const agents = deriveAgentStates(summaries, now);
  const queue = reviewQueue(summaries, now);
  const presentPaperIds = new Set(Object.keys(placements));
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
      <TodayStats items={statItems(stats, queue)} />
      <div className="office-page-main">
        <section className="office-floor" aria-labelledby="office-floor-title">
          <h2 id="office-floor-title" className="visually-hidden">
            オフィス
          </h2>
          <div className="office-floor-desks">
            {agents.map((state) => (
              <Desk
                key={state.agent}
                {...workerDesk(state)}
                agentColor={`--s-color-agent-${state.agent}`}
                papers={visiblePapers(placements, state.agent, summaries)}
                presentPaperIds={presentPaperIds}
                onSelect={() => selectAgent(state)}
              />
            ))}
            <Desk
              {...manager}
              agentColor={null}
              papers={visiblePapers(placements, 'manager', summaries)}
              presentPaperIds={presentPaperIds}
              onSelect={() => void navigate('/reviews')}
            />
          </div>
        </section>
        <div className="office-page-side">
          <ReviewQueuePanel
            items={reviewItems(queue.orders.slice(0, reviewPanelLimit), now)}
            hidden={Math.max(queue.count - reviewPanelLimit, 0)}
          />
          <ActivityLog entries={activityEntries(activity.slice(0, activityLimit))} />
        </div>
      </div>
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
