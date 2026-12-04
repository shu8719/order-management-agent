import { AnimatePresence, useReducedMotion } from 'motion/react';
import type { CSSProperties } from 'react';
import type { OrderSummary } from '../shared/data/data-source';
import { deskIds, paperLimit } from '../shared/domain/paper';
import type { AgentState } from '../shared/domain/agent-state';
import { CrewBubble } from './CrewBubble';
import type { DeskView } from './office-view';
import { workerDesk } from './office-view';
import './OfficeRoom.css';
import { visiblePapers } from './paper-plan';
import { RoomPaper } from './RoomPaper';
import { alertSize, crewLayout, paperSpot, roomArt, roomSize } from './room-layout';
import { useMotionPaused } from './use-motion-paused';
import { usePaperPlacements } from './use-paper-placements';

interface OfficeRoomProps {
  /** 5 つの係の状態 (受付係から回答係の順) */
  agents: readonly AgentState[];
  /** 課長の吹き出しの内容 */
  manager: DeskView;
  /** 係の名前を押したとき。確認画面へ移るか、注文の一覧を開くかは親が決める */
  onSelectAgent: (state: AgentState) => void;
  onSelectManager: () => void;
  /** 夜の絵にするか (実際に効いている配色が Dark か) */
  dark: boolean;
  /** 紙の置き場所を決める注文の一覧 */
  summaries: readonly OrderSummary[];
}

function artPosition(left: number, top: number, width?: number, height?: number): CSSProperties {
  return {
    '--art-x': `${left}px`,
    '--art-y': `${top}px`,
    ...(width === undefined ? {} : { '--art-w': `${width}px`, '--art-h': `${height}px` }),
  } as CSSProperties;
}

/**
 * ドット絵のオフィスの部屋 (768 × 624、拡大しない)。部屋の絵 (奥と手前の 2 枚) とキャラは飾りで、
 * 係の状態は吹き出しのリスト (係名のボタン、状態の札、ひとこと) が伝える。
 * 部屋の幅が 768px 未満なら、絵を消して、吹き出しをキャラ付きのカードとして縦に並べる。
 */
export function OfficeRoom({
  agents,
  manager,
  onSelectAgent,
  onSelectManager,
  dark,
  summaries,
}: OfficeRoomProps) {
  const [pausedByUser, togglePaused] = useMotionPaused();
  const reducedMotion = useReducedMotion() ?? false;
  const paused = pausedByUser || reducedMotion;
  const placements = usePaperPlacements(summaries, paused);
  const views = crewLayout.map((layout) => {
    const state = agents.find((agent) => agent.agent === layout.id);
    return { layout, state, view: state ? workerDesk(state) : manager };
  });
  return (
    <div className="office-room" data-paused={paused}>
      <div className="office-room-stage">
        <div
          className="office-room-scene"
          style={
            {
              '--room-width': `${roomSize.width}px`,
              '--room-height': `${roomSize.height}px`,
            } as CSSProperties
          }
        >
          <img
            className="room-art room-back"
            src={dark ? roomArt.back.night : roomArt.back.day}
            alt=""
            width={roomSize.width}
            height={roomSize.height}
          />
          {views.map(({ layout, view }) => (
            <img
              key={layout.id}
              className="room-art room-sprite"
              src={layout.seat.src}
              alt=""
              width={layout.seat.width}
              height={layout.seat.height}
              style={artPosition(
                layout.seat.left,
                layout.seat.top,
                layout.seat.width,
                layout.seat.height,
              )}
              data-typing={
                view.status === 'working' && layout.seat.frames > 1 && !paused ? '' : undefined
              }
            />
          ))}
          <img
            className="room-art room-front"
            src={dark ? roomArt.front.night : roomArt.front.day}
            alt=""
            width={roomSize.width}
            height={roomSize.height}
          />
          {views.map(({ layout, view }) =>
            view.status === 'waiting' ? (
              <span
                key={layout.id}
                className="room-art room-alert"
                aria-hidden="true"
                style={{
                  ...artPosition(layout.alert.left, layout.alert.top),
                  inlineSize: alertSize,
                  blockSize: alertSize,
                }}
                data-alert=""
              >
                !
              </span>
            ) : null,
          )}
          <div className="room-papers" aria-hidden="true">
            <AnimatePresence initial={false}>
              {deskIds
                .flatMap((desk) =>
                  visiblePapers(placements, desk, summaries).map((placement, index) => ({
                    placement,
                    spot: paperSpot(desk, index),
                    index,
                  })),
                )
                .map(({ placement, spot, index }) => (
                  <RoomPaper
                    key={placement.id}
                    placement={placement}
                    spot={spot}
                    still={paused}
                    tagged={index === 0}
                    depth={paperLimit - index}
                  />
                ))}
            </AnimatePresence>
          </div>
          <ul className="crew-list" aria-label="係の状態">
            {views.map(({ layout, state, view }) => (
              <CrewBubble
                key={layout.id}
                layout={layout}
                view={view}
                onSelect={() => (state ? onSelectAgent(state) : onSelectManager())}
              />
            ))}
          </ul>
          {/* 吹き出しのリストが部屋いっぱいに重なるので、押せるよう DOM の後ろ (手前) に置く */}
          <button
            type="button"
            className="room-art room-pause"
            aria-label="動きを止める"
            title="動きを止める"
            aria-pressed={pausedByUser}
            onClick={togglePaused}
          >
            <svg
              aria-hidden="true"
              width="16"
              height="16"
              viewBox="0 0 16 16"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.5"
            >
              <path d="M5 3v10M11 3v10" />
            </svg>
          </button>
        </div>
      </div>
    </div>
  );
}
