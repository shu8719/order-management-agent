/** 注文の要約の並びから、いちばん新しい updatedAt を返す。注文がなければ null。 */
export function latestUpdatedAt(
  summaries: readonly { readonly updatedAt: string }[],
): string | null {
  let latest: string | null = null;
  for (const { updatedAt } of summaries) {
    if (latest === null || Temporal.Instant.compare(updatedAt, latest) > 0) latest = updatedAt;
  }
  return latest;
}
