# AIオフィスのドット絵モック（写し）

見本のモック（Design canvas の `project/Main.dc.html`）と、その画像の写し。実装の参考で、アプリからは読み込まない（アプリの素材は `apps/web/src/assets/office/` に置く）。

| ファイル | モックのアセット ID | 役割 | 大きさ (px) |
| --- | --- | --- | --- |
| `assets/room-day.png` | 75e15cac… | 部屋（昼。Light） | 768×600 |
| `assets/room-night.png` | aeefed08… | 部屋（夜。Dark） | 768×600 |
| `assets/crew-intake.png` | 02d84933… | 受付係（上段左） | 45×69 |
| `assets/crew-extraction.png` | 1bfa6eb7… | 読取係（上段中） | 57×72 |
| `assets/crew-matching.png` | 489404a1… | 照合係（上段右） | 45×69 |
| `assets/crew-allocation.png` | ea905d46… | 在庫係（下段左） | 51×69 |
| `assets/crew-reply.png` | c9ea18b9… | 回答係（下段中） | 51×69 |
| `assets/crew-manager.png` | 525deeec… | 課長（下段右） | 39×63 |
| `assets/paper.png` | a0154ee7… | 紙（注文書） | 18×24 |

`Main.dc.html` は Design canvas の `./support.js` と `/_blob/` の URL を読み込むので、単体のファイルとしては開けない（開いても絵が出ない）。画像の実体は `assets/` の写しを見る。

画像はどれも等倍（モックの表示の大きさ＝画像の大きさ）。元の素材は 2dPig「Pixel Office」（CC0、https://creativecommons.org/publicdomain/zero/1.0/）。ワークスペース直下の `PixelOffice/` にある。
