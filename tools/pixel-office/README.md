# AI オフィスのドット絵を組み立てる

AI オフィスの部屋（3×2 の島型オフィス、768×640、4 倍）の絵を、pixel-agents の素材から組み立てるスクリプトと、その素材です。書き出した絵と座標は `apps/web/src/assets/office/` に置き、アプリはそこから読みます。

## 組み立て方

リポジトリの根元で実行します（Python 3 と `uv` が要ります。Pillow は `uv` がその場で入れます）。

```sh
uv run --with pillow python -I tools/pixel-office/build.py            # apps/web/src/assets/office/ に書き出す
uv run --with pillow python -I tools/pixel-office/build.py --check    # 書き出したものを確かめる
uv run --with pillow python -I tools/pixel-office/build.py --preview  # 承認用の見本を書き直す
```

- 書き出すもの: `room-back-{day,night}.png`（部屋の奥。人の後ろのものすべて。不透明）、`room-front-{day,night}.png`（部屋の手前。人の前に来る机の縁・パソコン・椅子の背もたれだけの透明の重ね）、`crew-<id>-seat.png`（部屋の中の座った姿。タイピングの 2 コマの横並び）、`crew-<id>-portrait.png`（正面向きの立ち姿、3 倍。カードと確認画面に使う）、`paper.png`、`layout.json`。
- `--check` で確かめること: 16 色（SWEETIE 16）以外の色と半透明の画素が無い。奥＋人（1 コマ目）＋手前を重ねると、承認された見本 `docs/superpowers/plans/pixel-office-v3-preview/room-day.png`・`room-night.png` と画素単位で同じ。`layout.json` に必須の項目（`step`・`bubble.badge`・`flow_arrows` も）があり、見本の `layout.json` と同じ値。画像の大きさが `layout.json` のとおり。吹き出し・番号札・矢印・紙の置き場が、人・パソコン・紙の置き場・ほかの吹き出し・II のボタンに重ならず、パソコンが人の正面にある。
- v2 の見本（`docs/superpowers/plans/pixel-office-v2-preview/`）は記録として残してあるだけで、`build.py` は読まない・書かない。
- 見本の `--preview` は、人も焼き込んだ部屋の絵・注記付きの絵・`layout.json` を書き直す。部屋の絵を変えたら、見た目を確かめてから `--preview` で見本も書き直し、`--check` を通す。
- `--check` は、`build.py` が今組み立てる絵と `layout.json` (メモリ上＝一時フォルダ) を、書き出し済みのファイルと 1 バイトずつ比べ、ずれがあれば失敗する。何も書き換えない。見本の `room-day-annotated.png` の注記の字は macOS のフォントを使うので、他の環境では同じ絵にならず、`--check` の対象外。
- `layout.json` は prettier の書式で書き出す（`apps/web` の `pnpm format:check` に掛からない）。

### 配置（v3）

```
奥の壁（ホワイトボード・窓 2 つ・観葉植物・時計・カレンダー）

   ① 受付係      ② 読取係      ③ 照合係      ← 上の列: 下向き（顔が見える）
  [机 → 机 → 机]
  [机 ← 机 ← 机 ↓]
   ⑥ 課長        ⑤ 回答係      ④ 在庫係      ← 下の列: 上向き（背中）
```

- 紙は時計回りに一周する（① → ② → ③ → 向かいの ④ → ⑤ → ⑥）。机の継ぎ目に濃い灰色の矢印を描き、`layout.json` の `flow_arrows` に位置を書く。
- 各人の PC はその人の正面（向かい合う 2 人は背中合わせ）。紙の置き場は PC の横の、紙が次へ進む側（上の列は右、下の列は左）。
- 吹き出しは 231×80 で、列ごとに 3 つ横に並ぶ（x = 18・268・518）。上の列は人の上（しっぽは下）、下の列は人の下（しっぽは上）。吹き出しの左上の内側 24×24（`bubble.badge`）に、アプリが手順の番号（`step`、1〜6）を出す。
- 課長の席は島の中（下の列の左）。課長は上向きで、座った姿は後ろ姿（灰色の髪）。正面の顔（portrait）は今までと同じ。

### 層の分け方

部屋は奥から手前へ順に描きます（床・壁 → 上の列の椅子と人 → 島の机 → 流れの矢印 → パソコン → 課長の卓上ライト・マグカップ → 下の列の人と椅子の背もたれ → 通路の小物）。描くたびに、どの描画がどの画素を最後に塗ったかを覚えておきます。人の 2 コマのどちらかが塗る画素は、次のように分けます。

- 部屋の奥: 人を描かずに描いた部屋の絵（人の下に隠れるところも描いてある）。
- 部屋の手前: その人より後に描いたもの（上の列の膝に掛かる島の机の縁とパソコン、下の列の椅子の背もたれ）が塗った画素だけ。

夜の光（モニターや卓上ライトの周りを 1 段明るくする）と影は、人の画素には掛けません。だから人の絵は昼も夜も同じ 1 枚です。

## 素材（pixel-agents）

- リポジトリ: https://github.com/pixel-agents-hq/pixel-agents （`main` のコミット `4dd14d612fd37d89ffbbc977959f572395c4eec8`）
- ライセンス: MIT。`Copyright (c) 2026 Pablo De Lucca`。全文は `LICENSE-pixel-agents.txt`。
- `gh api "repos/pixel-agents-hq/pixel-agents/contents/<path>"` で PNG と JSON だけを取り、使うものだけを `sources/` に置いた。`sources/` の下の道筋は元のリポジトリと同じ（例: `sources/webview-ui/public/assets/furniture/DESK/DESK_FRONT.png` は元の `webview-ui/public/assets/furniture/DESK/DESK_FRONT.png`）。pixel-agents のコードは実行していない。`sources/` の `manifest.json` は元のリポジトリの付属情報として置いてあるだけで、`build.py` は読まない（寸法や色は `build.py` に書いてある）。

取ったファイル:

- 床: `webview-ui/public/assets/floors/floor_2.png`
- 家具（どれも `manifest.json` と一緒に）: `webview-ui/public/assets/furniture/` の `DESK/DESK_FRONT.png`、`PC/PC_BACK.png`・`PC_FRONT_ON_1.png`、`CUSHIONED_CHAIR/CUSHIONED_CHAIR_FRONT.png`・`_BACK.png`、`WHITEBOARD/WHITEBOARD.png`、`CLOCK/CLOCK.png`、`PLANT/PLANT.png`、`PLANT_2/PLANT_2.png`、`BIN/BIN.png`。`PC_SIDE.png` と `CUSHIONED_CHAIR_SIDE.png` は v2 の回答係の席（横向き）で使った。v3 では使わないが、同じ `manifest.json` の組なので残してある（v2 で使った `COFFEE`・`SMALL_TABLE` は外した）
- 人の部品（128×96、下・上・右の 3 行 × 8 コマ、1 コマ 16×32）: `webview-ui/src/characters/art/` の `body/flat.png`・`body/bust.png`、`eyes/plain/{whites,iris.bottom,lashes}.png`、`eyes/lashes/{whites,iris.bottom,lashes}.png`、`hair/{slicked_back,bob,spiky,low_ponytail,short,high_ponytail}.png`、`top/long_sleeved_shirt.png`、`full/suit_and_tie.png`、`tie/suit_and_tie.png`、`jacket/{vest,blazer,bomber}.png`、`lanyard/lanyard.png`、`pants/{jeans,skirt,long_skirt}.png`、`shoes/sneakers.png`、`beard/moustache.png`、`shades/glasses.png`

人の絵のもとは JIK-A-4「MetroCity - Free Top Down Character Pack」（https://jik-a-4.itch.io/metrocity-free-topdown-character-pack 、pixel-agents の README に「The pixel art is based on the amazing work of JIK-A-4, Metro City」とある）。itch.io のページの Asset license は「Creative Commons Zero v1.0 Universal」（CC0）で、「You can use it as you wish.」「Credits are not necessary but would be appreciated.」とある（2026-12-04 に確認）。

自作（pixel-agents に無いもの。16 色だけで描いた）: 窓とブラインド、壁、カレンダー、コピー機、マグカップ、卓上ライト、紙、夜の光、机の 9 スライスと脚。

## 組み立ての決めごと

- 色: 素材の色は OKLab の距離で一番近い SWEETIE 16 の色に寄せ、そのうえで次を置き換える。
  - 机の木目（#ef7d57・#ffcd75・#b13e53・#5d275d に寄る）はスチールの灰色にする。黄色とオレンジは画面で「確認待ち」の色なので。昼は #94b0c2・#f4f4f4・#566c86・#333c57。夜は 1 段ずつ暗くする。
  - 椅子の緑のクッションは紺、パソコンの緑の画面は青。
  - 灰色の部品（髪・服・社員証）は、明るさの段を SWEETIE 16 の色の段に割り当てる。肌は #ffcd75・#ef7d57（日焼けは #ef7d57・#b13e53）、肌の輪郭は #5d275d。
- 人: 部品を pixel-agents の `LAYERS` の順（体 → 目 → ズボン → 上着 → 一式の服 → ネクタイ → ジャケット → 社員証 → 靴 → 髪 → ひげ → 眼鏡）に重ねる。部屋の中はタイピングの 2 コマ（シートの 4・5 コマ目 type1・type2）。1 コマ目（type1）が止まっているときの絵。正面の顔は立ち姿（2 コマ目 walk2）を 3 倍にした。確認画面の 42×36 の窓には `faceLeft`・`faceTop` から切り抜く（目が窓の上から 7 ドット目に来る）。
- 人と顔ぶれ: 課長（灰色の髪・眼鏡・口ひげ・スーツ）、受付係（ボブ・ベスト）、読取係（黒い髪・水色のシャツ・ネクタイ）、照合係（ポニーテール・ブレザー）、在庫係（短い髪・作業ジャンパー）、回答係（ポニーテール・青のブレザー）。
