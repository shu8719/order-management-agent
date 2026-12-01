#!/bin/sh
# technologies.tsv の正規表現が、各技術要素の現実的な書き方を取りこぼさないことを確かめる。
# 使い方: sh .claude/hooks/technologies.test.sh
# 計画の Technologies に要素を足したら、technologies.tsv の行と、ここの書き方の例を足す。
here=$(cd "$(dirname "$0")" && pwd)
tab=$(printf '\t')
fail=0
while IFS="$tab" read -r name sample; do
  re=$(awk -F '\t' -v n="$name" '$1 == n { print $2 }' "$here/technologies.tsv")
  if [ -z "$re" ]; then
    echo "technologies.tsv に無い: $name"; fail=1
  elif ! printf '%s\n' "$sample" | grep -Eq -- "$re"; then
    echo "取りこぼし: $name: $sample"; fail=1
  fi
done <<'EOF'
Container Queries	  container-type: inline-size;
Container Queries	  container: card / inline-size;
Container Queries	@container (inline-size >= 48rem) {
Container Queries	  padding-inline: 2cqi;
Container Queries	  style={{ containerType: 'inline-size' }}
corner-shape: squircle	  corner-shape: squircle;
corner-shape: squircle	  corner-top-left-shape: squircle;
corner-shape: squircle	  --s-shape-card: superellipse(2);
corner-shape: squircle	  style={{ cornerShape: shape }}
制御コンポーネントのフォーム	<form className="theme-form" onSubmit={handleSubmit}>
制御コンポーネントのフォーム	  <input type="radio" checked={option.value === value} onChange={() => onChange(option.value)} />
制御コンポーネントのフォーム	  const name = useId();
Context と useReducer のアプリ状態	const StateContext = createContext<AppState | null>(null);
Context と useReducer のアプリ状態	  const [state, dispatch] = useReducer(reducer, initialState);
Context と useReducer のアプリ状態	  const { theme } = useAppState();
Temporal API	const today = Temporal.Now.plainDateISO();
Temporal API	  date: Temporal.PlainDate;
field-sizing: content	  field-sizing: content;
field-sizing: content	  style={{ fieldSizing: 'content' }}
メディアクエリの範囲構文	@media (width >= 48rem) {
メディアクエリの範囲構文	  (48rem <= width < 64rem) {
メディアクエリの範囲構文	matchMedia('(width >= 48rem)')
カスタマイズ可能な select	  appearance: base-select;
カスタマイズ可能な select	select::picker(select) {
カスタマイズ可能な select	  <selectedcontent></selectedcontent>
カスタマイズ可能な select	<select value={value} onChange={(e) => onChange(e.currentTarget.value)}>
フォームの検証 (aria-invalid と :user-invalid)	  aria-invalid={error !== null}
フォームの検証 (aria-invalid と :user-invalid)	  input:user-invalid {
フォームの検証 (aria-invalid と :user-invalid)	  const error = validateMemberName(name);
フォームの検証 (aria-invalid と :user-invalid)	  <input required value={name} />
ARIA の Grid パターン	<table role="grid" aria-multiselectable="true">
ARIA の Grid パターン	  <td role="gridcell" aria-selected={selected} tabIndex={active ? 0 : -1}>
ARIA の Grid パターン	  const { onKeyDown } = useGridNavigation(rows, cols);
color-mix()	  background: color-mix(in oklch, var(--s-accent) calc(var(--heat) * 100%), transparent);
text-box	  text-box: trim-both cap alphabetic;
text-box	  text-box-trim: trim-both;
Popover API	<div popover="hint" id="tip">
Popover API	    tipRef.current?.showPopover();
Popover API	.tip:popover-open {
Anchor Positioning	  anchor-name: --slot;
Anchor Positioning	  style={{ anchorName: active ? '--slot' : undefined }}
Anchor Positioning	  position-anchor: --slot;
Anchor Positioning	  position-area: block-start span-inline-end;
Anchor Positioning	  position-try-fallbacks: flip-block, flip-inline;
Anchor Positioning	  min-inline-size: anchor-size(inline);
開閉の遷移 (@starting-style、allow-discrete、overlay)	  @starting-style {
開閉の遷移 (@starting-style、allow-discrete、overlay)	  transition: opacity 0.2s, overlay 0.2s allow-discrete, display 0.2s allow-discrete;
開閉の遷移 (@starting-style、allow-discrete、overlay)	  transition-behavior: allow-discrete;
View Transitions	    document.startViewTransition(() => flushSync(() => setSort(key)));
View Transitions	    listRef.current?.startViewTransition(update);
View Transitions	  view-transition-name: match-element;
View Transitions	::view-transition-old(*) {
sibling-index()	  animation-delay: calc(sibling-index() * 30ms);
Intl.DurationFormat	const fmt = new Intl.DurationFormat('en', { style: 'short' });
排他的な <details name>	<details name="option" open={selected === key}>
::details-content と interpolate-size	  &::details-content {
::details-content と interpolate-size	  interpolate-size: allow-keywords;
::details-content と interpolate-size	  block-size: calc-size(auto, size);
EOF
# 例を持たない技術要素が無いことも確かめる。
cut -f1 "$here/technologies.tsv" | while IFS= read -r name; do
  grep -qF "$name$tab" "$0" || { echo "書き方の例が無い: $name"; exit 1; }
done || fail=1
[ "$fail" = 0 ] && echo ok
exit "$fail"
