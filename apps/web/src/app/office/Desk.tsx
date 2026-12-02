import { AnimatePresence } from 'motion/react';
import { useId, type CSSProperties } from 'react';
import type { AgentStatus } from '../shared/domain/agent-state';
import { agentStatusLabels } from '../shared/ui/agent-labels';
import { Character, type CharacterMood, type CharacterMotion } from '../shared/ui/Character';
import './Desk.css';
import { DeskScene } from './DeskScene';
import { Paper } from './Paper';
import type { PaperPlacement } from './paper-plan';

interface DeskProps {
  name: string;
  role: string;
  status: AgentStatus;
  /** 吹き出しの主な作業 1 行 */
  text: string;
  /** 吹き出しの「ほか N 件」の N */
  others: number;
  /** 係の色の CSS 変数 (ネクタイ・社員証・モニターの線)。課長は null */
  agentColor: string | null;
  papers: readonly PaperPlacement[];
  /** 今どこかの机の上にある紙の ID。外れた紙が移っただけか、消えたのかを見分ける */
  presentPaperIds: ReadonlySet<string>;
  onSelect: () => void;
}

const moods: Record<AgentStatus, CharacterMood> = {
  working: 'normal',
  waiting: 'worried',
  done: 'happy',
  idle: 'normal',
};

const motions: Record<AgentStatus, CharacterMotion> = {
  working: 'typing',
  waiting: 'none',
  done: 'none',
  idle: 'breathing',
};

// 係の色は、状態から決まる custom property として style で渡す (ネクタイ・社員証・モニターの線)
function agentColorStyle(agentColor: string | null): CSSProperties | undefined {
  return agentColor ? ({ '--agent-color': `var(${agentColor})` } as CSSProperties) : undefined;
}

// 読み上げで区切りになる読点 (見た目には出さない)
function Pause() {
  return <span className="visually-hidden">、</span>;
}

/** オフィスの机 1 つ。ネイティブのボタンで、押すと親が注文の一覧を開くか確認画面へ移る。 */
export function Desk({
  name,
  role,
  status,
  text,
  others,
  agentColor,
  papers,
  presentPaperIds,
  onSelect,
}: DeskProps) {
  const kind = agentColor ? 'worker' : 'manager';
  const roleId = useId();
  return (
    <button
      type="button"
      className="desk"
      data-status={status}
      data-kind={kind}
      aria-describedby={roleId}
      style={agentColorStyle(agentColor)}
      onClick={onSelect}
    >
      {/* 読み上げの名前はボタンの中身から作る (例: 照合係、確認待ち、#1042 …、ほか1件)。
          そのため DOM は読む順に並べ、見た目の並び (吹き出し → 机 → 係名) は CSS の order で作る */}
      <span className="desk-name">
        {name}
        <Pause />
      </span>
      <span className="desk-bubble">
        <span className="state-pill" data-status={status}>
          {agentStatusLabels[status]}
        </span>
        <Pause />
        <span className="desk-bubble-text">{text}</span>
        {others > 0 && (
          <>
            <Pause />
            <span className="desk-others">ほか{others}件</span>
          </>
        )}
      </span>
      <span className="desk-scene" aria-hidden="true">
        <DeskScene manager={kind === 'manager'} />
        <span className="desk-character">
          <Character kind={kind} mood={moods[status]} motion={motions[status]} />
        </span>
        <span className="desk-papers">
          <AnimatePresence custom={presentPaperIds} initial={false}>
            {papers.map((placement) => (
              <Paper key={placement.id} placement={placement} />
            ))}
          </AnimatePresence>
        </span>
        {status === 'waiting' && <span className="desk-alert">!</span>}
      </span>
      <span id={roleId} className="desk-role" aria-hidden="true">
        {role}
      </span>
    </button>
  );
}
