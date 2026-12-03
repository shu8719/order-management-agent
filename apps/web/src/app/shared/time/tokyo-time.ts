const timeZone = 'Asia/Tokyo';

/** ISO 8601 の時刻を、東京の「月/日 時:分」(例: 12/2 9:41) にする。 */
export function formatTokyoDateTime(iso: string): string {
  const time = Temporal.Instant.from(iso).toZonedDateTimeISO(timeZone);
  return `${time.month}/${time.day} ${time.hour}:${String(time.minute).padStart(2, '0')}`;
}

/** ISO 8601 の時刻を、東京の「時:分」(例: 9:41) にする。 */
export function formatTokyoTime(iso: string): string {
  const time = Temporal.Instant.from(iso).toZonedDateTimeISO(timeZone);
  return `${time.hour}:${String(time.minute).padStart(2, '0')}`;
}

/** ISO 8601 の時刻を、東京の日付 (YYYY-MM-DD) にする。 */
export function tokyoDateOf(iso: string): string {
  return Temporal.Instant.from(iso).toZonedDateTimeISO(timeZone).toPlainDate().toString();
}

/** 日付 (YYYY-MM-DD) を「月/日」(例: 12/8) にする。 */
export function formatMonthDay(date: string): string {
  const day = Temporal.PlainDate.from(date);
  return `${day.month}/${day.day}`;
}

/**
 * CSV の出力の時刻から、ダウンロードするファイルの名前 (東京の時刻で juchu-YYYYMMDD-HHMM.csv) を作る。
 * サーバーの Content-Disposition (exports/csv.py の export_filename) と同じ形。
 */
export function exportFileName(iso: string): string {
  const t = Temporal.Instant.from(iso).toZonedDateTimeISO(timeZone);
  const pad = (n: number) => String(n).padStart(2, '0');
  return `juchu-${t.year}${pad(t.month)}${pad(t.day)}-${pad(t.hour)}${pad(t.minute)}.csv`;
}
