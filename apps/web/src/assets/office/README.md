# AI オフィスのドット絵

## 出典とライセンス

2dPig「Pixel Office」(CC0 1.0 Public Domain Dedication) をもとにしている。
https://creativecommons.org/publicdomain/zero/1.0/ (表示の義務はないが、感謝を込めて記す)

元の素材は、2dPig の「Pixel Office」のアセットパック (`PixelOffice.png`・`PixelOfficeAssets.png`、同梱の README・LICENSE は CC0 と明記)。

## ファイル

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
| `paper.png`           | 紙 (注文書)      | 18×24       |

どれも等倍 (元の 1 ドットを 3×3px にした大きさ) で表示する。拡大・縮小はしない。

## 元の素材から変えたところ

- 部屋の並べ替え: 元のサンプルの部屋から、机・家具を 3 列 × 2 段の配置に並べ直した (係 5 人と課長に 1 つずつ机を割り当てた)。
- 夜の色替え: 部屋の色を夜の配色に置き換えた `room-night.png` を足した。
- キャラ: `PixelOfficeAssets.png` の人物を 3 倍に拡大して切り出した。照合係 (`crew-matching.png`) は受付係と同じ人物の色違い。
- 紙: `PixelOfficeAssets.png` の紙を 3 倍にして切り出した。

ドットの形は元の素材のまま (にじませないよう `image-rendering: pixelated` で表示する)。

`crew-sprites.ts` (係ごとの絵の大きさ・顔の窓の位置) がここにあるのは、lint の境界のため。shared/ は feature と素材に、feature は他の feature に依存できないので、部屋 (office) と確認画面 (order-review) の両方が読めるのは `src/assets/` だけになる。
