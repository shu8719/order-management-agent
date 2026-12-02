#!/bin/sh
# ステップの終わりに、そのステップで使った技術要素の候補を出す。
# technologies.tsv の正規表現を、基準の commit から (このアプリの) src に足した行 (commit 済み、未 commit、未追跡のファイル) に当てる。
# テストのファイル (*.test.ts(x)) は、技術名を説明に書くだけのことがあるので除く。
# 文字列の照合なので誤検出を含む。使っていないものは、報告の前に除く。
# 使い方: step-technologies.sh [基準の commit (既定は HEAD)]
set -eu
base=${1:-HEAD}
here=$(cd "$(dirname "$0")" && pwd)
# アプリ (apps/web) のディレクトリで動かす。git の差分もこの配下の src だけを見る。
cd "$here/../.."
# 許可リストで確認なしに動くので、引数を git のオプションとして渡さない (--output= でのファイル書き込みなど)。
case $base in
  -*) echo "基準の commit ではない: $base" >&2; exit 2 ;;
esac
git rev-parse -q --verify --end-of-options "$base^{commit}" > /dev/null || { echo "基準の commit ではない: $base" >&2; exit 2; }
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT

# 足した行を 1 行ずつ、パスは paths、内容は lines の同じ行番号に置く。
git diff --relative --no-color --no-ext-diff -U0 --end-of-options "$base" -- src ':(exclude,glob)src/**/*.test.ts' ':(exclude,glob)src/**/*.test.tsx' |
  awk -v paths="$tmp/paths" -v lines="$tmp/lines" '
    /^\+\+\+ / { file = ($2 == "/dev/null") ? "" : substr($2, 3); next }
    /^\+/ && file != "" { print file > paths; print substr($0, 2) > lines }
  '
git ls-files --others --exclude-standard -- src ':(exclude,glob)src/**/*.test.ts' ':(exclude,glob)src/**/*.test.tsx' > "$tmp/untracked"
# awk は起動のたびに > で書き直すので、ファイルごとの awk は追記 (>>) にする
while IFS= read -r f; do
  awk -v f="$f" -v paths="$tmp/paths" -v lines="$tmp/lines" '{ print f >> paths; print >> lines }' "$f"
done < "$tmp/untracked"
touch "$tmp/paths" "$tmp/lines"

found=0
tab=$(printf '\t')
while IFS="$tab" read -r name re; do
  grep -nE -- "$re" "$tmp/lines" > "$tmp/hits" || continue
  found=1
  files=$(cut -d: -f1 "$tmp/hits" | awk 'NR == FNR { p[FNR] = $0; next } { print p[$1] }' "$tmp/paths" - | sort -u | paste -sd ',' - | sed 's/,/, /g')
  printf -- '- %s: %s\n' "$name" "$files"
  head -n 3 "$tmp/hits" | while IFS=: read -r n text; do
    printf '    %s: %s\n' "$(sed -n "${n}p" "$tmp/paths")" "$(printf '%s' "$text" | sed 's/^[[:space:]]*//' | cut -c1-160)"
  done
done < "$here/technologies.tsv"
[ "$found" = 1 ] || echo '検出なし'
