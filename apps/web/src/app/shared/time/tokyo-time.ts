const timeZone = 'Asia/Tokyo';

/** ISO 8601 の時刻を、東京の「月/日 時:分」(例: 12/2 9:41) にする。 */
export function formatTokyoDateTime(iso: string): string {
  const time = Temporal.Instant.from(iso).toZonedDateTimeISO(timeZone);
  return `${time.month}/${time.day} ${time.hour}:${String(time.minute).padStart(2, '0')}`;
}
