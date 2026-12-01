# pyright: reportUnknownMemberType=false, reportUnknownVariableType=false, reportMissingTypeStubs=false
"""パスワード設定のメールのリンクの形を確かめる（setup.sh・手での確認用）。

Admin SDK でリンクを作るだけで、どこにも送らない。リンク・oobCode・キーの値は表示しない。
`apiKey` が空だと、Firebase の既定の処理画面が "The selected page mode is invalid" になる。

リンクの apiKey は Identity Toolkit の設定 `client.apiKey`（読み取り専用。プロジェクトの
API キーのどれか）から入る。そのキーを消すと apiKey が空になる（初回の配置で実際に起きた）。

環境変数: GOOGLE_CLOUD_PROJECT, LINK_EMAIL（確かめに使う利用者。smoke 用の admin）,
VALID_API_KEYS（いまある API キーの値を改行区切りで。どれかと一致するかだけを表示する）
"""

import hashlib
import os
import sys
from urllib.parse import parse_qs, urlparse

import firebase_admin
from firebase_admin import auth


def main() -> int:
    firebase_admin.initialize_app(options={"projectId": os.environ["GOOGLE_CLOUD_PROJECT"]})
    link = auth.generate_password_reset_link(os.environ["LINK_EMAIL"])
    url = urlparse(link)
    query = parse_qs(url.query, keep_blank_values=True)
    api_key = (query.get("apiKey") or [""])[0]
    valid = [k for k in os.environ.get("VALID_API_KEYS", "").splitlines() if k]

    def digest(v: str) -> bytes:
        return hashlib.sha256(v.encode()).digest()

    exists = any(digest(api_key) == digest(k) for k in valid)

    print(f"host={url.netloc} path={url.path} mode={(query.get('mode') or [''])[0]}")
    print(f"apiKey present={bool(api_key)} refers to an existing key={exists}")
    print(f"oobCode present={bool((query.get('oobCode') or [''])[0])}")
    return 0 if api_key and exists else 1


if __name__ == "__main__":
    sys.exit(main())
