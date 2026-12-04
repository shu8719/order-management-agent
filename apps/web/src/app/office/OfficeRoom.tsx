import type { CSSProperties } from 'react';
import type { AgentState } from '../shared/domain/agent-state';
import { CrewBubble } from './CrewBubble';
import type { DeskView } from './office-view';
import { workerDesk } from './office-view';
import './OfficeRoom.css';
import { alertSize, crewLayout, roomArt, roomSize } from './room-layout';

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
  /** 繰り返しの動き (タイピング・「!」の弾み) を止める */
  paused?: boolean;
}

function artPosition(left: number, top: number): CSSProperties {
  return { '--art-x': `${left}px`, '--art-y': `${top}px` } as CSSProperties;
}

/**
 * ドット絵のオフィスの部屋 (768 × 600、拡大しない)。部屋の絵とキャラは飾りで、
 * 係の状態は吹き出しのリスト (係名のボタン、状態の札、ひとこと) が伝える。
 * 部屋の幅が 768px 未満なら、絵を消して、吹き出しをキャラ付きのカードとして縦に並べる。
 */
export function OfficeRoom({
  agents,
  manager,
  onSelectAgent,
  onSelectManager,
  dark,
  paused = false,
}: OfficeRoomProps) {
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
            className="room-art room-background"
            src={dark ? roomArt.night : roomArt.day}
            alt=""
            width={roomSize.width}
            height={roomSize.height}
          />
          {views.map(({ layout, view }) => (
            <img
              key={layout.id}
              className="room-art room-sprite"
              src={layout.sprite.src}
              alt=""
              width={layout.sprite.width}
              height={layout.sprite.height}
              style={artPosition(layout.sprite.left, layout.sprite.top)}
              data-typing={view.status === 'working' && !paused ? '' : undefined}
            />
          ))}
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
        </div>
      </div>
    </div>
  );
}
