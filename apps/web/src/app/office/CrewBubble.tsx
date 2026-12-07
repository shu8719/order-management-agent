import { useId, type CSSProperties } from 'react';
import { StateChip } from '../shared/ui/StateChip';
import './CrewBubble.css';
import type { CrewLayout } from './room-layout';
import { bubbleSize } from './room-layout';
import type { DeskView } from './office-view';

interface CrewBubbleProps {
  layout: CrewLayout;
  view: DeskView;
  onSelect: () => void;
}

// 吹き出しの位置は custom property で渡す (狭い幅のカードでは CSS が位置指定を外す)
function placement({ bubble, badge }: CrewLayout): CSSProperties {
  return {
    '--bubble-x': `${bubble.left}px`,
    '--bubble-y': `${bubble.top}px`,
    '--bubble-width': `${bubbleSize.width}px`,
    '--bubble-height': `${bubbleSize.height}px`,
    '--tail-x': `${bubble.tail.x}px`,
    '--badge-x': `${badge.left}px`,
    '--badge-y': `${badge.top}px`,
    '--badge-size': `${badge.size}px`,
  } as CSSProperties;
}

/**
 * 係の吹き出し (リストの 1 項目)。係名がネイティブのボタンで、押すと親が確認画面へ移るか、
 * 注文の一覧を開く。吹き出し全体を押せるよう、ボタンの当たりを項目いっぱいに広げている。
 * 部屋が狭いときは、正面向きの顔 (avatar) 付きのカードになる。
 * 番号 (紙の流れの順の 1〜6) は見た目の手がかり。リストの順が同じ並びで、スクリーンリーダーは
 * リストの「N 件中 M 件目」で順を伝えるので、番号は読み上げない (aria-hidden。読むと係名の前に二重になる)。
 */
export function CrewBubble({ layout, view, onSelect }: CrewBubbleProps) {
  const { portrait } = layout;
  const chipId = useId();
  const textId = useId();
  return (
    <li
      className="crew-bubble"
      data-status={view.status}
      data-tail={layout.bubble.tail.direction}
      data-others={view.others > 0 ? '' : undefined}
      style={placement(layout)}
    >
      <span className="crew-step" aria-hidden="true">
        {layout.step}
      </span>
      <img
        className="crew-avatar"
        src={portrait.src}
        alt=""
        width={portrait.width}
        height={portrait.height}
      />
      <div className="crew-body">
        <div className="crew-head">
          <button
            type="button"
            className="crew-name"
            aria-describedby={`${chipId} ${textId}`}
            onClick={onSelect}
          >
            {view.name}
          </button>
          <StateChip id={chipId} status={view.status} />
        </div>
        <p id={textId} className="crew-text">
          {view.text}
        </p>
        {view.others > 0 && <p className="crew-others">ほか{view.others}件</p>}
      </div>
      <span className="crew-tail room-art" aria-hidden="true" />
    </li>
  );
}
