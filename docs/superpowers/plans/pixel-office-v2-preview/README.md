# AIオフィス v2 の見た目の試作（承認用の静止画）

「島＋課長席」の配置で描き直したドット絵の部屋の静止画です。見た目を承認してもらうためのもので、アプリはまだ読み込みません。

**第 2 版（今の版）:** 部屋を狭くして、人と家具を大きくした（3 倍 → **4 倍**）。PC はそれぞれ使う人の正面の真ん中に置いた。

**第 2 版の書き直し（素材の組み立て、計画 `2026-12-04-pixel-office-v2.md` の Task 1）:** 絵は `tools/pixel-office/build.py --preview` が書き出す。アプリ用の層（奥・人・手前）を重ねた絵とこの見本が画素単位で一致するよう、次の 2 点だけ見本を書き直した（座標は変わらない）。
- 人の止まっている絵を、座ったコマ（8 コマ目）からタイピングの 1 コマ目（type1、4 コマ目）にした。人の絵をタイピングの 2 コマで動かすため。違いは受付係・読取係の机の縁のすぐ上の手の 4 ドットずつ（昼 8 ドット）。
- 夜の光（モニターの前を 1 段明るくする）を、人の画素には掛けないようにした。人の絵を昼夜で同じ 1 枚にするため。夜はさらに受付係の 2 ドットが変わった（夜 10 ドット）。
- `layout.json` の席の説明は `seat` から `place` に名前を変え、アプリ用の項目（`layers`・`paper`・人ごとの `seat`・`portrait`・`tail.direction`）を足した。中身はアプリの `apps/web/src/assets/office/layout.json` と同じ。

| ファイル | 内容 |
| --- | --- |
| `room-day.png` | 昼（Light）。**768×624**。16px タイル、原寸 192×156 を整数 4 倍（最近傍）に拡大 |
| `room-night.png` | 夜（Dark）。同じ配置で、部屋を暗くし、窓は夜景、モニターと課長の卓上ライトが光る |
| `room-day-annotated.png`（注記の字は macOS のフォントを使うので、他の環境では同じ絵にならない。`--check` の対象外） | 吹き出しの領域（赤枠）、人物の見えている範囲（緑枠）、PC（水色の枠と中心線）、席の名前、紙の置き場（黄色）、課長席、一時停止ボタンの領域。きれいな絵には枠を描いていません |
| `layout.json` | 768×624 の座標（CSS px、左上原点、`[x, y, w, h]`）。`canvas`（幅・**高さ 624**・倍率 4）、`bubble_size`、`pause_button`、人物ごとの `sprite_visible`（見えている範囲）、`sprite_frame`（16×32 のコマの 4 倍＝64×128 の枠。下半分は机に隠れる）、`bubble`（`box`、しっぽの向き `tail.direction`（`down` / `up`）と辺 `tail.edge` と位置 `tail.x`、指す先 `anchor`）、`seat`（座った姿の画像と位置）、`portrait`（正面の顔と、42×36 の窓の `faceLeft`・`faceTop`）、`desk`、`pc`（`box`、`center_x`、向き）、`paper_spot`（24×32＝紙 6×8 の 4 倍） |

## 配置

- 奥の壁: ホワイトボード、窓 2 つ（ブラインド付き。2 つ目は課長の後ろ）、観葉植物、時計、壁掛けカレンダー。v1 のスチール書棚は入らないので外した。
- 課長席: 壁の前、島の真上の真ん中（x=384）。課長は机の向こうで下（島の方）を向く。机に PC（課長の正面）、卓上ライト（左）、紙の置き場（PC の右）。
- 島: 48px 幅の机 4 つを 2×2 で突き合わせた島（原寸で x 48–144、y 66–106）。
  - 上段左 受付係・上段右 読取係（下向き。顔が見える）
  - 下段左 在庫係・下段右 照合係（上向き。背中が見える）
  - 島の左端（お誕生日席）に回答係（右向き。横顔）
  - 紙の流れ: 受付 → 読取 → 照合 → 在庫 → 回答 → 課長。空いた席はありません。
- 小物: 給湯台（カップ 2 つ）、机のマグカップ 2 つ、コピー機、ごみ箱、観葉植物。

### PC の位置（768×624 の座標、x は中心）

| 席 | 人の中心 | PC の中心 | PC の向き |
| --- | --- | --- | --- |
| 課長 | 384 | 384 | 背面（画面は課長の方） |
| 受付係 | 288 | 288 | 背面（画面は受付係の方） |
| 読取係 | 480（コマの中心。見えている範囲の中心は 478） | 480 | 背面 |
| 在庫係 | 288 | 288 | 正面（画面が見える） |
| 照合係 | 480 | 480 | 正面 |
| 回答係 | 同じ行（人 y 276–384、PC y 272–348）。PC は人のすぐ右（x 192–248） | — | 横向き（画面は左の回答係の方） |

上段の背面の PC と下段の正面の PC は、同じ列で背中合わせになる（島の真ん中の継ぎ目で少し重なる）。紙の置き場は PC の横で、人の下にはかからない（受付・読取・在庫は PC の右、照合は PC の左、回答は PC の下、課長は PC の右）。

### 吹き出し（231×80。v1 と同じ大きさ）

- 課長・受付・読取・回答: 頭の上。しっぽは下の辺（`tail.x` は、右へ伸ばす吹き出しで 24、左へ伸ばす吹き出しで 207）。受付と回答は左へ、読取と課長は右へ伸ばす。
- **妥協点（v1 と同じ）:** 在庫係・照合係（背中向き）の吹き出しは **人物の下**（y 538–618）に置き、しっぽは上の辺から人物を指す。頭の上は島の机（PC と紙）なので。
- 6 つの吹き出しは、互いにも一時停止ボタン（596, 12, 160×44）にも重ならず、人物・PC・紙の置き場にもかからない（スクリプトで確認済み）。重なるのは家具の一部だけ: 受付の吹き出しが観葉植物と壁の下端に、課長の吹き出しが後ろの窓にかかる。
- 余白は少ない: 課長の吹き出しは y=2 から始まり、回答の吹き出しは受付の吹き出しの 8px 下。

## 使った素材（pixel-agents-hq/pixel-agents、`main` @ `4dd14d6`）

どれも PNG と JSON を読み込んだだけで、リポジトリのコードは動かしていません。

家具・床（`webview-ui/public/assets/`）:

- `furniture/DESK/DESK_FRONT.png`: 9 スライスで 48×21（島の机）と 32×15（課長席）にし、脚を付けた
- `furniture/PC/PC_BACK.png`, `furniture/PC/PC_FRONT_ON_1.png`, `furniture/PC/PC_SIDE.png`
- `furniture/CUSHIONED_CHAIR/CUSHIONED_CHAIR_FRONT.png`, `…_BACK.png`, `…_SIDE.png`
- `furniture/WHITEBOARD/WHITEBOARD.png`, `furniture/CLOCK/CLOCK.png`
- `furniture/PLANT/PLANT.png`, `furniture/PLANT_2/PLANT_2.png`
- `furniture/BIN/BIN.png`, `furniture/COFFEE/COFFEE.png`, `furniture/SMALL_TABLE/SMALL_TABLE_FRONT.png`
- `floors/floor_2.png`（16px のタイル。明暗 2 段に色を当てた）
- 参考に読んだだけ: 各 `furniture/*/manifest.json`（大きさと占有タイル）、`default-layout-1.json`、`walls/wall_0.png`、`webview-ui/src/constants.ts`（座る位置のずれ `CHARACTER_SITTING_OFFSET_PX = 6`）
- v1 では使い、v2 で外したもの: `furniture/DOUBLE_BOOKSHELF/DOUBLE_BOOKSHELF.png`, `furniture/LARGE_PLANT/LARGE_PLANT.png`

人物（`webview-ui/src/characters/art/`）:

- `body/flat.png`, `body/bust.png`
- `eyes/plain/whites.png`, `eyes/plain/iris.bottom.png`, `eyes/plain/lashes.png`, `eyes/lashes/whites.png`, `eyes/lashes/iris.bottom.png`, `eyes/lashes/lashes.png`
- `hair/slicked_back.png`, `hair/bob.png`, `hair/spiky.png`, `hair/low_ponytail.png`, `hair/short.png`, `hair/high_ponytail.png`
- `top/long_sleeved_shirt.png`, `full/suit_and_tie.png`, `tie/suit_and_tie.png`
- `jacket/vest.png`, `jacket/blazer.png`, `jacket/bomber.png`, `lanyard/lanyard.png`
- `pants/jeans.png`, `pants/skirt.png`, `pants/long_skirt.png`, `shoes/sneakers.png`
- `beard/moustache.png`, `shades/glasses.png`
- 参考に読んだだけ: `art/wardrobe.json`、`characters/slots.ts`（重ねる順 `LAYERS`）、`characters/renderer.ts`、`characters/sheet.ts`、`core/src/assets/seatedFrame.ts`

自作（pixel-agents に無いもの。どれも 16 色だけで描いた）: 窓とブラインド（昼と夜景）、壁（上の縁、壁、腰板、幅木。`wall_0.png` の作りにならった）、壁掛けカレンダー、コピー機、マグカップ、卓上ライト、夜のモニターの光、机の 9 スライスと脚。

## 人物の組み立て方

pixel-agents の着せ替えと同じく、どの部品も 128×96 のシート（下・上・右の 3 行 × 8 コマ、1 コマ 16×32）。`slots.ts` の `LAYERS` の順（体 → 白目 → 瞳 → まつげ → ズボン → 上着 → 一式の服 → ネクタイ → ジャケット → 社員証 → 靴 → 髪 → ひげ → 眼鏡）に重ね、**タイピングの 2 コマ（4・5 コマ目の type1・type2）** を切り出した（止まっているときは type1）。正面の顔はアプリ用に立ち姿（2 コマ目）を 3 倍で書き出す。下向き＝1 行目、上向き＝2 行目、右向き＝3 行目。左右反転は使っていない。

灰色の部品（髪、シャツ、ジャケット、社員証など）は、アプリの HSL 着色ではなく、部品の中の明るさの段を暗い順に並べ、SWEETIE 16 の色の段（ramp）に割り当てた。体（肌）も明るさの段で、薄い肌＝#ffcd75 と #ef7d57、日焼け肌＝#ef7d57 と #b13e53、輪郭＝#5d275d。

| 役 | 向き | 体 | 髪 | 服 |
| --- | --- | --- | --- | --- |
| 課長 | 下 | flat | slicked_back（灰色＝年配） | 濃い灰色のスーツとネクタイ（`full/suit_and_tie` を #333c57 に寄せた）、えんじのネクタイ、眼鏡、灰色の口ひげ |
| 受付係 | 下 | bust | bob（赤茶） | 白いブラウス、紺のベスト、緑の社員証 |
| 読取係 | 下 | flat（日焼け） | spiky（黒） | 水色のシャツ、赤いネクタイ（`tie/suit_and_tie` をシャツに重ねた）、青い社員証 |
| 照合係 | 上 | bust | low_ponytail（赤茶） | 白いシャツ、青緑のブレザー、青い社員証 |
| 在庫係 | 上 | flat（日焼け） | short（黒に近い灰） | 白いシャツ、灰色の作業ジャンパー（bomber）、緑の社員証 |
| 回答係 | 右 | bust | high_ponytail（紺がかった黒） | 白いシャツ、青のブレザー、緑の社員証 |

## 色（SWEETIE 16）の決めごと

- 2 枚とも、全画素が SWEETIE 16 の 16 色のどれか（スクリプトで確認。使っているのは 15 色）。素材の色は、まず OKLab の距離で一番近い色に寄せ、そのうえで下の置き換えを意図して行った。
- **木目の置き換え:** 机・給湯台の木目は OKLab で #ef7d57 / #ffcd75 / #b13e53 / #5d275d に寄る。オレンジと黄色は「確認待ち」の色なので、**スチール家具の灰色に置き換えた**（日本の事務所のスチール机のイメージ）。昼: #ef7d57→#94b0c2、#b13e53→#566c86、#5d275d→#333c57、#ffcd75→#f4f4f4。夜は 1 段ずつ暗くした（#566c86 / #333c57 / #1a1c2c / #94b0c2）。
- 椅子の緑のクッションは紺（#29366f と #3b5dc9）、PC の緑の画面は青（#41a6f6 と #73eff7）に置き換えた。
- 床: 昼は #41a6f6 に #3b5dc9 の目地（今のアプリの青い床を引き継いだ）。夜は #29366f に #1a1c2c の目地。壁: 昼は #f4f4f4 と #94b0c2、夜は #566c86 と #333c57。
- 黄色とオレンジの面積: 昼 0.18% と 0.28%、夜 0.19% と 0.24%。人が大きくなったので v1 より少し増えた。使っているのは顔と手の肌、時計の縁、カレンダーの赤い帯、夜の卓上ライトだけで、床・机・壁には使っていない。
- 影（素材の半透明の黒）は、下の色を 1 段暗い色に置き換えた。
- 夜: モニターの前と卓上ライトの周りだけ、机と床の色を 1 段明るくした（まだらな網点）。そのほかの家具は 1 段暗くした。人物は暗くせず、光も人には掛けない。

## ライセンス

- **pixel-agents:** MIT License。`Copyright (c) 2026 Pablo De Lucca`。家具・床・人物の部品を含め、リポジトリ全体が MIT（家具や床について別の出典やライセンスの表記は見当たらない）。この絵を使うときは、MIT の著作権表示と許諾文を一緒に置く（全文: `tools/pixel-office/LICENSE-pixel-agents.txt`、リポジトリの `LICENSE`、アプリに同梱の `apps/web/public/licenses/pixel-agents.txt`）。
- **人物の絵の元（JIK-A-4「MetroCity - Free Top Down Character Pack」 https://jik-a-4.itch.io/metrocity-free-topdown-character-pack ）:** pixel-agents の README に「The pixel art is based on the amazing work of JIK-A-4, Metro City」とある。itch.io のページ（2026-12-04 に確認）の記載:
  - 本文: 「This is a completely free asset pack for top down games.」「You can use it as you wish.」「Credits are not necessary but would be appreciated.」
  - More information の「Asset license」: 「Creative Commons Zero v1.0 Universal」（CC0）
  - 作者のコメント（商用利用の質問への返事）: 「Yes you can also use it in a commercial project. ;-)」
- **結論:** 公開リポジトリの非営利の授業課題で、手を加えた絵を、クレジット付きでコミットしてよい。CC0 は権利を放棄していて、クレジットも任意（ただし歓迎される）。ページには「再配布」「改変」という言葉そのものは無いが、「You can use it as you wish.」と CC0 の表示がそれを含む。実際に守る条件は pixel-agents の MIT（著作権表示と許諾文を残す）だけ。
- 表記の例: 「ドット絵素材: Pixel Agents（© 2026 Pablo De Lucca, MIT License）。人物は JIK-A-4『MetroCity』（CC0）にもとづく」

## 作り方

192×156 の画素の表を Python（Pillow）で組み立て、4 倍に拡大して書き出す。スクリプトと素材は `tools/pixel-office/`（`uv run --with pillow python -I tools/pixel-office/build.py --preview`）。座標の正本は `layout.json`。
