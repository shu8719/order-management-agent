"""在庫の取り込み（段5）を本番で確かめる。手で実行する（smoke.sh には入れない）。

見本の会社で、在庫表を取り込み → 差分を見る → 未反映の CSV 出力をすべて選んで反映 → 在庫と仮引当の
変化を表示する。未反映の出力すべての注文の仮引当を片付けるので、デモ用の会社でだけ使う
（毎回の smoke に入れない理由）。同じ会社で繰り返しても、2回目以降は未反映の出力が無く、在庫表の値が
入るだけ。

使い方（リポジトリの根で）:
  uv run --project services/backend python infra/deploy/smoke_import.py \
    data/samples/inventory-sheets/zaiko-utf8.csv
前提: gcloud にログイン済み（Secret Manager から API キーと smoke 用 admin のパスワードを読む）。
環境変数: PROJECT_ID（既定 order-management-agent-26）、
SMOKE_ADMIN_EMAIL（既定 smoke-admin@example.com）、API_URL（既定 https://<PROJECT_ID>.web.app）
秘密（API キー・パスワード・ID トークン）は表示しない。失敗したら理由を出して 1 で終わる。
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

PROJECT_ID = os.environ.get("PROJECT_ID", "order-management-agent-26")
SMOKE_ADMIN_EMAIL = os.environ.get("SMOKE_ADMIN_EMAIL", "smoke-admin@example.com")
API_URL = os.environ.get("API_URL", f"https://{PROJECT_ID}.web.app")


def fail(message: str) -> None:
    print(f"FAIL: {message}", file=sys.stderr)
    sys.exit(1)


def secret(name: str) -> str:
    result = subprocess.run(
        [
            "gcloud",
            "secrets",
            "versions",
            "access",
            "latest",
            f"--secret={name}",
            f"--project={PROJECT_ID}",
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        fail(f"could not read secret {name}")
    return result.stdout.strip()


def sign_in() -> httpx.Client:
    response = httpx.post(
        "https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword",
        headers={"X-Goog-Api-Key": secret("firebase-web-api-key")},
        json={
            "email": SMOKE_ADMIN_EMAIL,
            "password": secret("smoke-admin-password"),
            "returnSecureToken": True,
        },
        timeout=30,
    )
    if response.status_code != 200:
        fail(f"sign-in failed: {response.status_code}")
    token = response.json()["idToken"]
    return httpx.Client(
        base_url=f"{API_URL}/api", headers={"Authorization": f"Bearer {token}"}, timeout=60
    )


def get_json(client: httpx.Client, path: str) -> Any:
    response = client.get(path)
    if response.status_code != 200:
        fail(f"GET {path}: {response.status_code}")
    return response.json()


def inventory(client: httpx.Client) -> dict[str, tuple[int, int]]:
    codes = {p["id"]: p["code"] for p in get_json(client, "/products")}
    return {
        codes[i["product_id"]]: (i["on_hand"], i["provisional"])
        for i in get_json(client, "/inventory")
    }


def main() -> None:
    if len(sys.argv) != 2:
        fail("usage: smoke_import.py <sheet path>")
    sheet = Path(sys.argv[1])
    if not sheet.is_file():
        fail(f"sheet not found: {sheet}")
    client = sign_in()

    before = inventory(client)
    exports = get_json(client, "/exports")["items"]
    unreflected = [e for e in exports if e["reflected_in_import_id"] is None]
    orders = sum(e["order_count"] for e in unreflected)
    print(f"exports: {len(exports)} (unreflected {len(unreflected)}, orders {orders})")

    upload = client.post(
        "/inventory/imports",
        files={"file": (sheet.name, sheet.read_bytes(), "application/octet-stream")},
    )
    print("upload:", upload.status_code)
    if upload.status_code != 200:
        fail("upload was not accepted")
    draft = upload.json()
    changed = [row for row in draft["rows"] if not row["unchanged"]]
    print(
        f"draft: rows {len(draft['rows'])} changed {len(changed)} "
        f"unreadable {len(draft['unreadable_rows'])} unknown {draft['unknown_codes']}"
    )

    if inventory(client) != before:
        fail("inventory changed before apply")
    print("before apply: inventory and provisional unchanged")

    body = {
        "version": draft["version"],
        "rows": draft["rows"],
        "reflected_export_ids": [e["id"] for e in unreflected],
    }
    applied = client.post(f"/inventory/imports/{draft['id']}/apply", json=body)
    print("apply:", applied.status_code)
    if applied.status_code != 200:
        fail("apply was not accepted")
    result = applied.json()
    print("status:", result["status"], "reflected exports:", len(result["reflected_export_ids"]))

    again = client.post(
        f"/inventory/imports/{draft['id']}/apply", json={**body, "reflected_export_ids": []}
    )
    code = again.json().get("code") if again.status_code != 200 else None
    print("apply twice:", again.status_code, code)
    if again.status_code != 409:
        fail("second apply should be 409 version_conflict")

    after = inventory(client)
    print(f"{'code':8} {'on_hand':>15} {'provisional':>15}")
    for key in sorted(set(before) | set(after)):
        b, a = before.get(key, (None, None)), after.get(key, (None, None))
        if a != b:
            print(f"{key:8} {b[0]!s:>6} -> {a[0]!s:<6} {b[1]!s:>6} -> {a[1]!s:<6}")
    print(
        "total provisional:",
        sum(v[1] for v in before.values()),
        "->",
        sum(v[1] for v in after.values()),
    )
    left = [e for e in get_json(client, "/exports")["items"] if e["reflected_in_import_id"] is None]
    print("unreflected exports after:", len(left))
    if left:
        fail("unreflected exports remain")
    print("OK")


if __name__ == "__main__":
    main()
