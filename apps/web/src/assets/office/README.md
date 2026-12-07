# AI オフィスのドット絵

## 3×2 の島型オフィス (pixel-agents から組み立てた絵)

`tools/pixel-office/build.py` が書き出す。手で直さず、スクリプトを直して書き出し直す (組み立て方・取った素材の元のパス・色の置き換えは `tools/pixel-office/README.md`)。

### 出典とライセンス

- pixel-agents (https://github.com/pixel-agents-hq/pixel-agents 、コミット `4dd14d6`) の家具・床・人の部品をもとにしている。MIT License、`Copyright (c) 2026 Pablo De Lucca` (全文は `tools/pixel-office/LICENSE-pixel-agents.txt`)。
- 人の絵のもとは JIK-A-4「MetroCity - Free Top Down Character Pack」(CC0 1.0、https://jik-a-4.itch.io/metrocity-free-topdown-character-pack)。
- 窓・壁・カレンダー・コピー機・マグカップ・卓上ライト・紙・夜の光は自作。

### ファイル

| ファイル                                      | 役割                                                                             | 大きさ (px)             |
| --------------------------------------------- | -------------------------------------------------------------------------------- | ----------------------- |
| `room-back-day.png` / `room-back-night.png`   | 部屋の奥 (人の後ろのものすべて。不透明)                                          | 768×640                 |
| `room-front-day.png` / `room-front-night.png` | 部屋の手前 (人の前に来る机の縁・パソコン・椅子の背もたれ。透明の重ね)            | 768×640                 |
| `crew-<id>-seat.png`                          | 部屋の中の座った姿。タイピングの 2 コマの横並び (1 コマ目が止まっているときの絵) | 128×128 (1 コマ 64×128) |
| `crew-<id>-portrait.png`                      | 正面向きの立ち姿 (3 倍)。カードと確認画面の顔                                    | 42〜48 × 84〜90         |
| `paper.png`                                   | 紙 (注文書)                                                                      | 24×32                   |
| `layout.json`                                 | 座標 (部屋の左上が原点、`[x, y, w, h]`)                                          | —                       |

`<id>` は `intake`・`extraction`・`matching`・`allocation`・`reply`・`manager`。部屋の絵は 1 ドット = 4px、顔 (portrait) は 1 ドット = 3px の等倍で表示し、拡大・縮小しない。

席は 3×2 の島。上の列 (下向き) に ① 受付係・② 読取係・③ 照合係、下の列 (上向き、後ろ姿) に右から ④ 在庫係・⑤ 回答係・⑥ 課長。紙は時計回りに一周し、机の継ぎ目に流れの矢印が描いてある。

重ねる順は、部屋の奥 → 人 → 部屋の手前 → 紙 → 吹き出し → 「動きを止める」。奥＋人 (1 コマ目)＋手前を重ねると、承認された見本 (`docs/superpowers/plans/pixel-office-v3-preview/room-day.png`・`room-night.png`) と画素単位で同じになる (`build.py --check` で確かめる)。人の絵は昼も夜も同じ。

### `layout.json`

- `canvas`: 部屋の大きさ (`width` 768・`height` 640・`scale` 4)。
- `layers`: 重ねる順 (`order`) と、奥・手前の昼夜の画像名。`paper`: 紙の画像と大きさ。
- `bubble_size`: 吹き出しの大きさ `[231, 80]`。`pause_button.box`: 「動きを止める」(II の 44×44 のボタン) の場所。`flow`: 紙が回る順 (= 手順の番号の順)。`flow_arrows`: 机の継ぎ目の矢印の向き (`right` / `down` / `left`) と位置 (絵に描いてある。アプリは描かない)。
- `people.<id>`:
  - `step` (手順の番号 1〜6)・`label`・`place`・`facing` (`down` / `up`)
  - `seat`: 座った姿の画像と、置く位置 (`left`・`top`)、1 コマの大きさ (`width`・`height`)、コマ数 (`frames`)。`sprite_frame` と同じ枠。
  - `sprite_visible`: 部屋の中で見えている人の範囲 (上の段は机の上に出ているところだけ)。
  - `portrait`: 正面の顔の画像と大きさ、`scale`、確認画面の 42×36 の窓に入れる切り抜きの左上 (`faceLeft`・`faceTop`)。
  - `bubble`: `box`、しっぽ `tail` (`direction` は `down` か `up`。下の列の在庫係・回答係・課長は `up` で、吹き出しは人の下。`edge` はしっぽを出す辺、`x` は吹き出しの左端からの位置)、しっぽが指す点 `anchor`、手順の番号を出す場所 `badge` (吹き出しの左上の内側の 24×24)。
  - `desk`・`pc` (`box`・`center_x`・向き)・`paper_spot` (紙を置く位置。パソコンの横の、紙が次へ進む側)。

## アプリでの使い方

- `crew-sprites.ts` (係ごとの正面向きの絵 `crewPortraits`、画像の URL を引く `artUrl`) がここにあるのは、lint の境界のため。shared/ は feature と素材に、feature は他の feature に依存できないので、部屋 (office) と確認画面 (order-review) の両方が読めるのは `src/assets/` だけになる。
- 部屋の座標は `apps/web/src/app/office/room-layout.ts` が `layout.json` から作る。紙の置き場 (`paperSpots`) は `layout.json` の `paper_spot` そのもの (`room-layout.ts` が決めるのは札を付ける側とずれだけ)。「!」の位置 (`alertSpots`) は `room-layout.ts` に手で置いた値。`room-layout.test.ts` が、紙の山 (3 枚)・札・「!」が、人・パソコン・吹き出し・互いに掛からないことを確かめる。
- タイピングは `seat` の 2 コマの横並びを `object-position` の `steps(2)` で切り替え、その場で替える (止める・動きを減らす設定では 1 コマ目)。
- 前の絵 (Pixel Office by 2dPig、CC0) のファイルは消した。画面の表記は `ドット絵素材: Pixel Agents（© 2026 Pablo De Lucca、MIT）・Metro City by JIK-A-4（CC0）` で、「Pixel Agents」は MIT の許諾文 `apps/web/public/licenses/pixel-agents.txt` (ビルドで `dist/licenses/` に入る) へのリンク。元の全文は `tools/pixel-office/LICENSE-pixel-agents.txt`、リポジトリの `LICENSE` にも「Third-party: pixel-agents」として残してある。
