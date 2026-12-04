# AI オフィスのドット絵

## 島型オフィス (pixel-agents から組み立てた絵)

`tools/pixel-office/build.py` が書き出す。手で直さず、スクリプトを直して書き出し直す (組み立て方・取った素材の元のパス・色の置き換えは `tools/pixel-office/README.md`)。

### 出典とライセンス

- pixel-agents (https://github.com/pixel-agents-hq/pixel-agents 、コミット `4dd14d6`) の家具・床・人の部品をもとにしている。MIT License、`Copyright (c) 2026 Pablo De Lucca` (全文は `tools/pixel-office/LICENSE-pixel-agents.txt`)。
- 人の絵のもとは JIK-A-4「MetroCity - Free Top Down Character Pack」(CC0 1.0、https://jik-a-4.itch.io/metrocity-free-topdown-character-pack)。
- 窓・壁・カレンダー・コピー機・マグカップ・卓上ライト・紙・夜の光は自作。

### ファイル

| ファイル                                      | 役割                                                                             | 大きさ (px)             |
| --------------------------------------------- | -------------------------------------------------------------------------------- | ----------------------- |
| `room-back-day.png` / `room-back-night.png`   | 部屋の奥 (人の後ろのものすべて。不透明)                                          | 768×624                 |
| `room-front-day.png` / `room-front-night.png` | 部屋の手前 (人の前に来る机の縁・パソコン・椅子の背もたれ。透明の重ね)            | 768×624                 |
| `crew-<id>-seat.png`                          | 部屋の中の座った姿。タイピングの 2 コマの横並び (1 コマ目が止まっているときの絵) | 128×128 (1 コマ 64×128) |
| `crew-<id>-portrait.png`                      | 正面向きの立ち姿 (3 倍)。カードと確認画面の顔                                    | 42〜48 × 84〜90         |
| `paper.png`                                   | 紙 (注文書)                                                                      | 24×32                   |
| `layout.json`                                 | 座標 (部屋の左上が原点、`[x, y, w, h]`)                                          | —                       |

`<id>` は `intake`・`extraction`・`matching`・`allocation`・`reply`・`manager`。部屋の絵は 1 ドット = 4px、顔 (portrait) は 1 ドット = 3px の等倍で表示し、拡大・縮小しない。

重ねる順は、部屋の奥 → 人 → 部屋の手前 → 紙 → 吹き出し → 「動きを止める」。奥＋人 (1 コマ目)＋手前を重ねると、承認された見本 (`docs/superpowers/plans/pixel-office-v2-preview/room-day.png`・`room-night.png`) と画素単位で同じになる (`build.py --check` で確かめる)。人の絵は昼も夜も同じ。

### `layout.json`

- `canvas`: 部屋の大きさ (`width` 768・`height` 624・`scale` 4)。
- `layers`: 重ねる順 (`order`) と、奥・手前の昼夜の画像名。`paper`: 紙の画像と大きさ。
- `bubble_size`: 吹き出しの大きさ `[231, 80]`。`pause_button.box`: 「動きを止める」の場所。`flow`: 紙が回る順。
- `people.<id>`:
  - `label`・`place`・`facing` (`down` / `up` / `right`)
  - `seat`: 座った姿の画像と、置く位置 (`left`・`top`)、1 コマの大きさ (`width`・`height`)、コマ数 (`frames`)。`sprite_frame` と同じ枠。
  - `sprite_visible`: 部屋の中で見えている人の範囲 (上の段は机の上に出ているところだけ)。
  - `portrait`: 正面の顔の画像と大きさ、`scale`、確認画面の 42×36 の窓に入れる切り抜きの左上 (`faceLeft`・`faceTop`)。
  - `bubble`: `box`、しっぽ `tail` (`direction` は `down` か `up`。照合係・在庫係だけ `up` で、吹き出しは人の下。`edge` はしっぽを出す辺、`x` は吹き出しの左端からの位置)、しっぽが指す点 `anchor`。
  - `desk`・`pc` (`box`・`center_x`・向き)・`paper_spot` (紙を置く位置。パソコンの横)。

## 2dPig の部屋 (前の絵。島型オフィスに差し替えたら消す)

今のアプリはまだ次の絵を読む。島型オフィスに差し替えたら (計画 `docs/superpowers/plans/2026-12-04-pixel-office-v2.md` の Task 2)、ファイルとこの節を消す。

2dPig「Pixel Office」(CC0 1.0 Public Domain Dedication) をもとにしている。https://creativecommons.org/publicdomain/zero/1.0/ (表示の義務はないが、感謝を込めて記す)。元の素材は 2dPig の「Pixel Office」のアセットパック (`PixelOffice.png`・`PixelOfficeAssets.png`、同梱の README・LICENSE は CC0 と明記)。

| ファイル              | 役割             | 大きさ (px) |
| --------------------- | ---------------- | ----------- |
| `room-day.png`        | 部屋 (昼。Light) | 768×600     |
| `room-night.png`      | 部屋 (夜。Dark)  | 768×600     |
| `crew-intake.png`     | 受付係           | 45×69       |
| `crew-extraction.png` | 読取係           | 57×72       |
| `crew-matching.png`   | 照合係           | 45×69       |
| `crew-allocation.png` | 在庫係           | 51×69       |
| `crew-reply.png`      | 回答係           | 51×69       |
| `crew-manager.png`    | 課長             | 39×63       |

どれも等倍 (元の 1 ドットを 3×3px にした大きさ) で表示する。部屋は元のサンプルの机・家具を 3 列 × 2 段に並べ直し、夜の色替えを足した。キャラと紙は `PixelOfficeAssets.png` から 3 倍にして切り出した (照合係は受付係と同じ人物の色違い)。

`crew-sprites.ts` (係ごとの絵の大きさ・顔の窓の位置) がここにあるのは、lint の境界のため。shared/ は feature と素材に、feature は他の feature に依存できないので、部屋 (office) と確認画面 (order-review) の両方が読めるのは `src/assets/` だけになる。
