// Intl.DurationFormat の ja は「3 分 20 秒」と空白を入れるので、画面の表記 (例: 12分) は自前で作る。

function split(seconds: number) {
  const total = Math.max(0, Math.floor(seconds));
  return {
    hours: Math.floor(total / 3600),
    minutes: Math.floor((total % 3600) / 60),
    seconds: total % 60,
  };
}

/** 待ち時間。分の単位で丸める (例: 12分、2時間5分、1分未満)。 */
export function formatWait(seconds: number): string {
  const { hours, minutes } = split(seconds);
  if (hours > 0) return `${hours}時間${minutes}分`;
  return minutes > 0 ? `${minutes}分` : '1分未満';
}

/** 処理時間 (例: 45秒、3分20秒、1時間2分)。 */
export function formatDuration(seconds: number): string {
  const { hours, minutes, seconds: rest } = split(seconds);
  if (hours > 0) return `${hours}時間${minutes}分`;
  return minutes > 0 ? `${minutes}分${rest}秒` : `${rest}秒`;
}
