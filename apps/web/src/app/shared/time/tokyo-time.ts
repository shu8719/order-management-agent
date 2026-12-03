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

/** 日付 (YYYY-MM-DD) を「月/日」(例: 12/8) にする。 */
export function formatMonthDay(date: string): string {
  const day = Temporal.PlainDate.from(date);
  return `${day.month}/${day.day}`;
}
