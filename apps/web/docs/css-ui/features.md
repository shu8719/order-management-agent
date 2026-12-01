# CSS&UI 機能の観察リファレンス

このアプリで活用するモダン CSS & UI の機能を、対応状況、fallback、一次資料とともに整理したリファレンスである。

## 方針

- 目標は Baseline newly available。`.browserslistrc` と stylelint の `plugin/use-baseline` が同じ方針で検査する
- Baseline 到達済み: Chrome、Safari、Firefox で出荷済み。そのまま使う
- Progressive Enhancement (`@supports`): 先行実装の機能は `@supports (<その機能>) { }` で包み、fallback を先に書く
- 対応状況は MDN の Browser Compatibility Data (`mcp__mdn__get-compat`) で確認した desktop の最初の対応バージョン
- 出典は仕様と MDN を優先する。ブラウザの発表記事は補足

## Baseline 到達済み (Widely / Newly Available)

| 機能                                                                                             | 使う場所                                                                                                                                     | Chrome                    | Safari                    | Firefox                   | 出典                                                                                                                                                                                                                                                                                                                                                                                    |
| ------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------- | ------------------------- | ------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| container queries (size。`container-type: inline-size`、`@container`)                            | AI オフィスの机の並び (3 列から減らす)、注文の確認の 2 列 (原本と明細・操作) から 1 列への切替                                               | 105                       | 16                        | 110                       | [CSS Conditional 5](https://drafts.csswg.org/css-conditional-5/#container-queries)、[MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/At-rules/@container) `@container`                                                                                                                                                                                                  |
| `<dialog>` と `popover` 属性 (`:popover-open`)                                                   | 係の注文一覧 (オフィスの机を選ぶと開く)、注文書のアップロード、まとめて承認の画面 (`<dialog>`)。popover は机から開く係の注文一覧にも使える   | Baseline Widely available | Baseline Widely available | Baseline Widely available | [HTML 仕様](https://html.spec.whatwg.org/multipage/interactive-elements.html#the-dialog-element) `dialog`、[HTML 仕様](https://html.spec.whatwg.org/multipage/popover.html#the-popover-attribute) `popover`、[MDN dialog](https://developer.mozilla.org/en-US/docs/Web/HTML/Reference/Elements/dialog)、[MDN Popover API](https://developer.mozilla.org/en-US/docs/Web/API/Popover_API) |
| View Transitions (same-document、`view-transition-name: match-element`、`view-transition-class`) | 画面の遷移 (ナビ・確認画面への移動)、注文一覧の並び替えと絞り込み                                                                            | 137 (`match-element`)     | 18.4                      | 144                       | [CSS View Transitions 1](https://drafts.csswg.org/css-view-transitions/)、[`match-element`](https://drafts.csswg.org/css-view-transitions-2/#auto-vt-name)、[`view-transition-class`](https://drafts.csswg.org/css-view-transitions-2/#view-transition-class-prop)、[MDN ViewTransition](https://developer.mozilla.org/en-US/docs/Web/API/ViewTransition)                               |
| `@media (prefers-reduced-motion)`                                                                | オフィスの動き (作業中のタイピング、確認待ちの「!」の弾み) と View Transitions を止める。`utilities.css` で animation と transition を止める | 74                        | 10.1                      | 63                        | [Media Queries 5](https://drafts.csswg.org/mediaqueries-5/#prefers-reduced-motion)、[MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/At-rules/@media/prefers-reduced-motion) `prefers-reduced-motion`                                                                                                                                                                   |
| `light-dark()`、`color-mix()`、`@property`、oklch                                                | 全体の tokens (Light / Dark、係の状態の色: 作業中=青、確認待ち=橙、完了=緑、待機=灰)                                                         | 123 / 111 / 85 / 111      | 17.5 / 16.2 / 16.4 / 15.4 | 120 / 113 / 128 / 113     | [`light-dark()`](https://drafts.csswg.org/css-color-5/#light-dark)、[`color-mix()`](https://drafts.csswg.org/css-color-5/#color-mix)、[CSS Properties and Values API](https://drafts.css-houdini.org/css-properties-values-api/)、[CSS Color 4 oklch](https://drafts.csswg.org/css-color-4/#ok-lab)                                                                                     |
| `@layer`                                                                                         | 全体。`@layer base, global, layout, components, utilities, theme` の順にスタイルを管理する                                                   | Baseline Widely available | Baseline Widely available | Baseline Widely available | [CSS Cascade 5](https://drafts.csswg.org/css-cascade-5/#layering)、[MDN](https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/At-rules/@layer) `@layer`                                                                                                                                                                                                                           |

## Progressive Enhancement (`@supports` 対象)

このアプリで今のところ `@supports` で包む機能は決めていない。使うときは、MDN の互換表で確認したうえで、次の形式で足す。

| 機能 | 使う場所 | fallback | Chrome | Safari | Firefox | 出典 |
| ---- | -------- | -------- | ------ | ------ | ------- | ---- |

## 行の足し方

1. MDN の互換表で Chrome / Safari / Firefox の対応を確認する
2. 3 ブラウザで出荷済みなら上段、そうでなければ Progressive Enhancement の表に fallback とともに書く
3. 出典は仕様と MDN の URL を書く。番組や非公開の資料は書かない
