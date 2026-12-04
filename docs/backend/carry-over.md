# 段0〜1からの持ち越し

出典は段0〜1の進行記録。行末は扱う場所（段2の Task 番号、段3以降、本番前）。

## 段2で扱う

- 401 と 403 の切り分け、設定・ユーザー・取引先・品番の読み取りAPI: 段2 Task 2
- Firebase の REST キーを query string ではなく `X-Goog-Api-Key` ヘッダで渡す（URL とログへのキー漏れ対策）: 段2 Task 2
- OpenAPI に 409 / 502 を載せる: 段2 Task 2
- 招待の `InviteRequest.email` を email 型にする: 段2 Task 2
- ローカル開発モード、`/api` プレフィックス: 段2 Task 3
- `stage_runs` に input / model / tokens / duration を記録する: 段2 Task 4（列は Task 1）
- AI呼び出しの差し替え口（Llm ポート）、受付（intake）: 段2 Task 4
- アルファ付き画像を白背景に合成する（今は黒になる）: 段2 Task 5
- アップロードのエラーコード（image_too_large を含む）を日本語の文言に対応させる: 段2 Task 10
- 注文のサマリー・今日の統計: 段2 Task 6
- 注文の一覧・詳細: 段2 Task 7
- 承認・再開・再計算・差し戻し・再実行・一括操作: 段2 Task 8
- 試行回数の上限（MAX_STAGE_ATTEMPTS）は、過去の全試行ではなく claim の回数で数え、再開で数え直せるようにする（`orders.attempt_floors`）: 段2 Task 8
- 前進したとき `review_reasons` を消すかどうかを再開の流れで決める: 段2 Task 8
- CSV 出力: 段2 Task 9
- 本番へのデプロイ（Vertex AI、GCS 署名付き URL のための IAM signBlob、Hosting の rewrite）: 段2 Task 11
- 削除した利用者の Firestore リスナーが本当に止まるか、本物の Firestore で確かめる: 段2 Task 11
- 画面側の文言・設計書の細かい直し（ui-spec / prd のマイナー指摘: ルール7/8の文言、stats/today・activity・members の形、品番マスタ・在庫/設定/回答の下書きの受け入れ条件、viewer の CSV 出力履歴、features.md の残り、再実行の位置、確認画面行の文言、待ち時間の基準）: 段2 Task 10
- フロント計画のマイナー: 机クリックの優先順位（複数の注文が待つとき）、一覧ダイアログ項目の遷移先、e2e が step-6 の完了条件にしかない、a11y のルート走査が step 2-5 に広がっていない、step-5 の招待で役割を選ぶ、step-4 の viewer にボタンが出ないテスト、step-1 と生成型の順序依存、step-6 の再実行後リダイレクトのテスト: 段2 Task 10
- `exports.reflected_in_import_id` に複合外部キーを足す（inventory_imports テーブルができたとき）: 段5
- ユーザーのメールは会社ごとに一意（UNIQUE(tenant_id, email)）: 段2 Task 1（済）
- outbox の未送信行の部分索引: 段2 Task 1（済）

## 段3以降

- fakes の細部: 重複時に fail_next が消費される、`ReviewCriteria` の default と default_factory: 段3以降
- d.ts のフィールド順がアルファベット順: 段3以降
- テストの整理: 型エイリアスの重複、名前が実際より大きく言っているテスト: 段3以降
- テスト不足の補充: disable_and_revoke の失敗後の再試行、招待の副作用のロールバック、cli.main の終了コード2: 段3以降
- 不要コードの掃除: `_ = Role`、未使用の filename 引数、未使用の run_all fixture / ctx 引数: 段3以降
- Firebase のエラー本文を捨てている、既定の httpx.Client を閉じていない: 段3以降
- outbox の検証が set で順序を見ない、stale_writes_first のハンドラ内ポーリング assert が失敗時に分かりにくい: 段3以降
- pdfium のドキュメントを閉じていない、exif_transpose のコピーでメモリを使う、壊れたフレームのテストが2つのコードを許す: 段3以降
- 上限超過が handler のエラー文を上書きする、`claim(...) is not None` だけの空のassert、共有テストDBで見回りの検証が緩い、`_load` に行ごとの保護がない: 段3以降
- api-keys update が stderr を隠す、stale-queued の見回りでテストの結合が増える: 段3以降
- 見回りが sent_at に見回り開始時刻を入れる（実害はほぼない）: 段3以降
- 送れない task 行が古いまま残ると注文が queued のままになる。古い未送信行を知らせる警報: 段3以降
- outbox の肥大化の後始末、同じ種類の先頭詰まり（100件）、行ごとの送信済み記録: 段3以降
- 作れない summary 行が同じ注文の後続を止める（上限と警報）: 段3以降
- 日付の ISO 文字列が1秒内で順序を誤る問題、アクティビティを `at` で並べる前に決める: 段3以降
- 同じ version で引き継いだ summary の updatedAt が揃わない: 段3以降
- 古い summary が最後に着く問題（put_order_summary は低い version で上書きしない）: 段3以降
- 初回に task が尽きて queued のまま止まる注文を、見回りが再登録する: 段3以降
- 次の段階の試行番号は outbox の task 試行も見る、`stage=done` を先に拒否: 段3以降
- テナントの管理者行ロックで招待・無効化が直列になる（規模が小さいうちは許容）: 段3以降
- 招待まわり（再招待でメールが再送される、claim と行のずれ、ロック順によるデッドロック、create_tenant の再実行）: 段3以降
- 招待のトランザクションが HTTP 呼び出しをまたぐ、put_member が commit より先になる: 段3以降
- 競合の修正を2セッションのテストで確かめる: 段3以降
- Firestore ルールのテスト（tsc を回す、permission-denied を確かめる、claim の不一致）: 段3以降
- tenants CLI に FirestoreSummaryStore をつなぎ、最初の管理者の members を本物の Firestore に書く、送ったメールを表示する: 段3以降
- tenants のゲート（SECURITY DEFINER は全社を読める）の前提を文書にし、`pg_has_role` で締める案: 段3以降
- エラー経路のテストで SQLSTATE を確かめる、ロール別ルートのテストで 500 を許さない: 段3以降
- ORM の外部キーは単一列で DB は複合（create_all を使わない）、pyright ignore の位置: 段3以降
- ポリシーのテストが pg_get_expr の文字列に依存（PG のメジャー版に敏感。イメージは pg17 固定）: 段3以降
- outbox.order_id は NOT NULL。注文に結びつかない行が出たら見直す: 段3以降
- PDF の先頭が byte 0 でない場合・BigTIFF の扱い、20MB ちょうど・30ページちょうどのテスト: 段3以降
- pdfium の 25MP 超過（0.999 の安全率）、MAX_FRAMES_PROBE と max_pages の統一、DecompressionBomb 警告のログ: 段3以降
- fakes 自体のテスト、CSV 一括登録のリクエストモデル、Firestore のタイトル除去（入れ子は未対応）、datetime が TS で文字列になる: 段3以降
- テストの順序依存（outbox → runner → crash_recovery）、10分超の未送信 task の二重配信: 段3以降
- 一括登録（マスタ）の計画: 段3以降

## 本番前

- Cloud SQL のバックアップ、削除保護
- Cloud Build 専用のサービスアカウント（今は Editor を持つ既定の compute SA）
- worker の ingress を internal にする
- bucket の権限を狭める
- ベースイメージの digest 固定
- Firestore の削除保護
- setup.sh: juhacchu_app に public の CREATE も juhacchu_migrator のメンバーも与えない。Cloud SQL の既定ユーザーが BYPASSRLS ロールを作れるか確かめる
- マイグレーションは juhacchu_migrator で直接ログインして実行する（postgres からの SET ROLE はしない）
- サーバー側で使う FIREBASE_WEB_API_KEY は HTTP リファラ制限なし（API 制限で絞る）。Firebase の自動 Browser key は無制限なので絞る
- Cloud Tasks キューの再試行設定: maxAttempts=5、minBackoff=10s、maxBackoff=300s、maxDoublings=4。キューは API で作る（queue.yaml にしない）
- CloudTasksQueue に region と invoker サービスアカウントを渡す
- Cloud Run のリクエストサイズ上限（アプリ側にボディ上限がない）
- 招待メールの日本語テンプレートと、こちらの React ページへのカスタムアクション URL
- bootstrap_db が既存ロールのパスワードを同期しない、operator が BYPASSRLS を持てないときは警告だけ
- 秘密がコマンド引数に一時的に出る（setup.sh の --root-password、smoke.sh）、.dockerignore に .env* がない
- deploy.sh が未コミットの作業木にも HEAD の SHA を付ける
- 本番の会社に常設のスモーク用管理者がいる（スモーク用の会社に分ける）、README に実在の UUID が載っている
- setup.sh と README で link apiKey の出どころの説明が食い違う、check_action_link が API 制限を見ない
- 期限切れ processing の再登録が A+1 を使い回す（tombstone 約1時間、1分ごとに outbox 1行）
- commit_result が task_max > run_max のとき再利用するのは、将来の「差し戻し」で危ない
- apps/web の `.mise.local.toml.template` が `*.local.*` で無視される、`.mcp.json` が npx を使う、step-technologies.sh --relative の基準

## 段2の実装で見つかり、段3以降に持ち越すもの

段2（`docs/superpowers/plans/2026-12-03-stage2-vertical-slice.md`）の各作業のレビューと、ブランチ全体のレビューで見つかった細かい指摘。

### 段3で扱う

- マスタの画面: `GET /inventory`・`PUT /customers`・`PUT /products` が 501 のため、本物版の品番マスタ・在庫の画面は「この機能はまだ使えません」を出す。それまでは運営者が `load-masters`（infra/deploy/README.md）で取引先・品番を入れる
- 候補のカードの在庫数と「おすすめ」の印（`MatchCandidate` の契約の変更）、照合・在庫・回答の本物の処理
- `load-masters`: 任意の列（fax・email）が CSV に無いと、更新時にその値を消す（README に書く）。見出しの重複を見逃す
- 取引先コードの重複の確かめが大文字小文字を区別する（`PUT /customers` を作るときに backend の一意の規則とそろえる）
- 画面: CSV のダウンロードの失敗と `useInventory` の失敗が、処理されない Promise の拒否になる
- 検索の EXISTS（品名）は 1 ページ分に限らず絞り込み全体に効く。件数が増えたら trigram の索引を足す。注文一覧は 1 行ごとに要約を作る（1 ページ約60回の問い合わせ）
- 読取の前処理: 傾き 0.5〜1.25° の密なページと、一部の ±3° の疎なページは補正しない（安全側）。白紙のページの推定値は意味がない（適用はしない）。段4で本物のスキャンを使って見直す
- LLM の文字列に NUL（`\x00`）が入ると明細の保存に失敗する（`clean()` で取り除く）
- `stage_runs.error` とログに、IntegrityError の SQL の値（業務の値。秘密ではない）が残る。`hide_parameters=True` と切り詰めを検討
- 設定の 422（`InvalidSettings`）は `detail` が文字列で、OpenAPI の HTTPValidationError と形が違う
- `LineEdit`・`HeaderEdit` は OpenAPI では null を許す型のまま（null の 422 は説明文にだけある）。`SkipReason` が契約の Literal と二重
- `parse_role(...) or "viewer"` が読めない役割を黙って viewer にする（DB の CHECK で起きないはず）
- テストの細部: 他社をまたぐ複合外部キーのテストは 9 本中 1 本、RLS のテストの重複、`models.py` が会社つきの一意制約を写していない、0002〜0004 の downgrade を試していない、`test_intake_is_idempotent` の台本が 2 件で使うのは 1 件、`httpx.Client` の型注釈が残る、`canned.py` の層の向き、単一値の parametrize、位置で比べる assert、`q` の `_`・`\` と組み合わせのテスト、CLAHE の効果のテスト、ページの置き場所の規則が 3 か所にある
- 手元用: HttpTaskQueue のスレッドと既送の名前を片付けない・30秒の時間切れ・プロセスごとの重複除け、dev.py の終了待ちと例外の扱い、dev_seed と cli.py の重複、`root.py` が environment を直接見る
- 空の `role="status"` の `<p>` が flex の gap を 1 つ増やす

### 本番前に足す

- smoke.sh: スモーク用管理者のパスワードと期限付き URL がコマンド引数に一時的に出る（`--rawfile`・`--config` にする）。needs_review の分岐は本物ではまだ通していない
- 利用停止のあと、開いている Firestore の購読に新しい注文が届かないことを本物で確かめる（段2の Task 11 では本物のアカウントを止めることになるので見送った）
- Hosting から Cloud Run への中継は約60秒で時間切れになる。遅い回線で 20MB を送ると届かないことがある

## 段3の実装で見つかり、段4以降に持ち越すもの

段3（`docs/superpowers/plans/2026-12-04-stage3-clerks.md`）の各作業のレビューと、ブランチ全体のレビューで見つかった細かい指摘。

### 段4（評価）で扱う

- 照合の基準 `match_similarity_min` と `MATCH_MARGIN_MIN = 0.05` を評価データで決め直す。決めきれず確認待ちになる割合も見る: 段4 Task 5・Task 6（済。差の下限は会社の設定 `match_margin_min` にし、既定は **0.05 のまま**と決めた。類似度の下限 0.5 も変えない。Task 6 の測り直しで差 0.03〜0.05 のベクトル検索の行は v1 と v1-holdout で 8行・1位の誤り 0 で、決めておいた 10行に届かなかった。候補の 0.03 は、評価の組を増やしたとき（v2 や本物の注文書）に同じ数え方で数え直す。`data/eval/reports/2026-12-04-round1-analysis.md`）
- 傾き補正の基準（1.3倍）を本物のスキャンで見直す（段2から）: 段4 Task 5 で合成の組 v1 の表を作った（1.3 で 70ページ中 60 が合い、10 は 0.6〜1.4° のまま。しすぎ・逆向きはどの倍率でも 0）。段4では **1.3 のまま**と決めた（済。合成の傾きに傾きによる誤りが無く、合成だけで前処理を変えない）。下げる候補 1.1 は、本物のスキャンが手に入ったときに決める（段5以降）
- 照合: 1回の埋め込みの保存が全件0になったとき途中で戻り、一部だけ埋め込まれた品番で探すことがある（その場合は止めて再試行にする）。読んだ時点の品番の一覧に無い行を候補から落とす（問い合わせで code・name・単価も取る）。丸めた類似度で判断している（判断は丸める前の値で）: 段4 Task 5（済）
- 照合のテストの抜け: 人が決めた行の数量・単価の理由、差がちょうど 0.05 のとき、品番や品名の一致が2件あるときにベクトル検索へ進むこと: 段4 Task 5（済）
- 埋め込みの応答にトークン数が無いと 0 として記録する: 段4 Task 5（済。null にして、評価の報告で「不明」）
- 初めて大きな品番マスタを埋め込むと、引継ぎの期限（3分）を超えることがある（安全だが遅い）: 段4では扱っていない（評価の見本のマスタは40件で、`run_eval.py` が注文の前に1回だけ埋め込む。1回 572 トークン）。本番で大きなマスタを入れる前（段5以降・本番前）に、マスタを書いたときに埋め込みを先に作る仕組みか、期限の見直しを決める（残す）
- ダミー注文書: 別の seed で注文番号が重ならないことのテストが弱い（同じ発行日にそろえて確かめる）: 段4では扱っていない（テストは今も `test_order_numbers_differ_across_seeds` の seed 1・2 の30件だけ）。実際の組 v1（seed 20261205、50件）と v1-holdout（seed 20261206、20件）の注文番号は重ならないことを確かめた。テストの強化は段5以降（残す）

### 段5（在庫の取り込み）で扱う

- 確定・出力した注文の仮引当は、在庫の取り込みで片付くまで残る（設計書11.5）。デモの会社では繰り返すほど在庫が減る。戻し方は `infra/deploy/README.md` の運営者用の SQL
- 在庫数の直接の修正は後勝ち（版番号なし）
- 在庫の取り込みの行で、同じ品番の重複・上限を超える数の文言

### 画面・細部

- 回答納期を入れた明細で、在庫情報なし・製作日数なしのときも「回答納期を決めてください」と出る
- 在庫係の案と同じ日を人が入れても、人が決めた印が付かない
- 架空データ版で、回答で止まった注文の再開が processing のままになる
- 確認画面の品番・取引先の一覧の読み込みの失敗に、処理が無い（画面は使える）
- 文面の値から山括弧を黙って消す（A<B → AB）
- 回答の下書きを人が直す API ができたら、回答係の上書きと衝突する
- 回答係の入力にプロンプトのハッシュを残す
- 詳細の問い合わせ回数のテスト、候補の UUID を2回読む、query.py の型の ignore
- 0007 より前の注文は在庫係の判定が空（その注文の在庫係が動き直すまで）
- smoke.sh: 照合で止まったときの失敗の文に理由を出す、回答納期の +30日を日本時間・営業日で計算する
- 見本のマスタの email・fax は前後の空白を除かない
- 実装者の全体の実行で一度だけ失敗したテスト（再現せず。全体のレビューで3回とも通った）

## 段4の評価で見つかり、段5以降に持ち越すもの

段4（`docs/superpowers/plans/2026-12-05-stage4-evaluation.md`）の評価の結果（`data/eval/reports/2026-12-04-round1-analysis.md`）と、ブランチ全体のレビューで見つかったもの。

### 読取・照合

- 単価の列の読み落とし: 段4の最終レビューで、単価のある行がほかにある注文では単価の空を指摘するようにした（S9）。残るのは、AI が単価の列をまるごと読み落とした注文（単価の欄が無い書式と見分けられず止まらない）。取引先ごとの書式（単価の列があるか）を確定した注文から覚え、列があるはずなのに空なら指摘する確かめを段5以降で足す。品番の欄がある行の品番の空も止めない（照合は品名で続くので影響は小さい）
- 注文番号の形の確かめ（取引先ごと）: 確信度 0.99 の注文番号の読み誤り（「8B」の 8 の読み落とし）は確認の基準で拾えない。その取引先の確定した注文の注文番号の形（長さ・字の種類の並び）を覚え、合わなければ指摘する。確定した注文が無い取引先は確かめない。効き目は、新しい holdout の組（v1・v1-holdout とは別の seed）で測る
- 承認で単位を直したときのやり直し: 単位が同じ品名の品番の選び分けに効くようになったが、承認で単位を直すと在庫係からやり直す（7.2 規則5）ままで、照合はやり直さない。照合からやり直すか、直した単位と決まった品番の単位が違えば知らせる確かめを足す
- 品名が略された同じ品名の品番（「BRG 6204ZZ」の個と箱）: ベクトル検索に進み、1位が違うことがある。候補の中で品名の同じ品番を単位（と単価）で選ぶ規則を、`tune.py` の試算と合わせて足す
- 全角の英数字の品名: 「Ｍ５ｘ２０」を「M5 x 20」と空白を足して読む（確信度 0.99）。全角の英数字の扱いをプロンプトに書き、別の holdout の組で測る
- 照合の候補に同じ品名の品番を足すようにした（S10）ので、`match_candidates` は 3件を超えることがある。画面の候補の数の見え方を、本物の注文で確かめる

### 本番前

- 保存する AI の出力の大きさの上限: 読取の AI の答え（`stage_runs.output`、評価の `extraction_raw`）をそのまま保存している。本番の前に、保存する大きさの上限（切り詰めか、上限を超えたら失敗にする）を決める

### 評価の道具

- `run.json` に、評価の会社に入れた在庫・入荷予定の CSV（`data/samples/inventory.csv`・`inbound.csv`）の sha256 を残す（M4。今は組の目録の sha256 だけで、品番マスタ・取引先はその生成器の版に入るが、在庫・入荷予定は入らない。在庫を変えると在庫係の止まりを回ごとに比べられない）

### 画面

- 設定の画面（確認の基準）: 保存した後、入力欄と基準の元の値（`initial`）を API の値で作り直さない。API や CLI で丸めの無い値（例: 差の下限 0.0333）が入っている会社では、表示（3.3%）と保存された値がずれたまま残り、画面を開き直すまで直らない
