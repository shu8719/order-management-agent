interface DeskSceneProps {
  /** 課長の机には、最終承認待ちの紙を入れる「確認待ちの箱」を置く */
  manager: boolean;
}

/** 机とモニター (モック mock-2-palette.html の desk)。モニターの画面の線は係の色。 */
export function DeskScene({ manager }: DeskSceneProps) {
  return (
    <svg className="desk-scene-art" viewBox="0 0 210 116" aria-hidden="true" focusable="false">
      <rect className="desk-monitor" x="40" y="50" width="52" height="34" rx="6" />
      <rect className="desk-screen" x="45" y="55" width="42" height="24" rx="3" />
      <path className="desk-screen-lines" d="M50 62 H74 M50 68 H80 M50 74 H66" />
      <rect className="desk-top" x="8" y="78" width="194" height="26" rx="10" />
      <rect className="desk-edge" x="10" y="96" width="190" height="6" rx="3" />
      {manager ? (
        <path className="desk-box" d="M136 62 H190 L186 80 H140 Z" />
      ) : (
        <>
          <rect className="desk-tray" x="140" y="64" width="34" height="16" rx="3" />
          <path className="desk-tray-lines" d="M145 69 H168 M145 74 H160" />
        </>
      )}
      <path className="desk-plant" d="M196 78 Q190 66 196 60 Q202 66 196 78 Z" />
    </svg>
  );
}
