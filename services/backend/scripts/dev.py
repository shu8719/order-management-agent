"""手元で api（:8000）・worker（:8001）・1分ごとの見回りを動かす。

    docker compose up -d postgres                  # リポジトリの根で
    ./infra/firestore/node_modules/.bin/firebase emulators:start \\
        --project demo-juhacchu --only auth,firestore   # 別の端末で
    uv run python scripts/dev.py setup             # 初回: DB ユーザー3つとマイグレーション
    uv run python scripts/dev.py seed              # 初回: 開発用の種（会社・利用者・取引先・品番）
    uv run python scripts/dev.py                   # 起動（Ctrl-C で止める）

足りないもの（DB・エミュレータ）は、名前を挙げて知らせて止まる。
"""

import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import httpx
from sqlalchemy import text

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parents[1]
PG = "127.0.0.1:5432/juhacchu"
URLS = {
    "juhacchu_migrator": f"postgresql+psycopg://juhacchu_migrator:migrator-pw@{PG}",
    "juhacchu_app": f"postgresql+psycopg://juhacchu_app:app-pw@{PG}",
    "juhacchu_operator": f"postgresql+psycopg://juhacchu_operator:operator-pw@{PG}",
}
ROLES = {
    "juhacchu_migrator": ("migrator-pw", "NOBYPASSRLS"),
    "juhacchu_app": ("app-pw", "NOBYPASSRLS"),
    "juhacchu_operator": ("operator-pw", "BYPASSRLS"),
}
ADMIN_URL = f"postgresql+psycopg://postgres:postgres@{PG}"
API_PORT, WORKER_PORT = 8000, 8001
AUTH_EMULATOR, FIRESTORE_EMULATOR = "127.0.0.1:9099", "127.0.0.1:8080"
PROJECT = "demo-juhacchu"


def local_env() -> dict[str, str]:
    env = dict(os.environ)
    env.update(
        JUHACCHU_ENVIRONMENT="local",
        JUHACCHU_DATABASE_URL=URLS["juhacchu_app"],
        JUHACCHU_PROJECT_ID=PROJECT,
        JUHACCHU_WORKER_URL=f"http://127.0.0.1:{WORKER_PORT}",
        GOOGLE_CLOUD_PROJECT=PROJECT,
        FIRESTORE_EMULATOR_HOST=FIRESTORE_EMULATOR,
        FIREBASE_AUTH_EMULATOR_HOST=AUTH_EMULATOR,
    )
    # AI は既定で決まった応答。本物の Gemini は JUHACCHU_LLM=vertex と JUHACCHU_LLM_PROJECT で
    env.setdefault("JUHACCHU_LLM", "canned")
    return env


def reachable(hostport: str) -> bool:
    host, port = hostport.split(":")
    try:
        with socket.create_connection((host, int(port)), timeout=1):
            return True
    except OSError:
        return False


def preflight(*, need_db: bool = True, need_emulators: bool = True) -> list[str]:
    problems: list[str] = []
    if need_db and not reachable("127.0.0.1:5432"):
        problems.append("PostgreSQL (127.0.0.1:5432): run `docker compose up -d postgres`")
    if need_emulators:
        if not reachable(AUTH_EMULATOR):
            problems.append(f"Firebase Auth emulator ({AUTH_EMULATOR}): start the emulators")
        if not reachable(FIRESTORE_EMULATOR):
            problems.append(f"Firestore emulator ({FIRESTORE_EMULATOR}): start the emulators")
    return problems


def require(problems: list[str]) -> None:
    if problems:
        print("Cannot start; missing:", file=sys.stderr)
        for p in problems:
            print(f"  - {p}", file=sys.stderr)
        raise SystemExit(2)


def setup() -> None:
    """DB ユーザー・拡張・権限を整え、juhacchu_migrator でマイグレーションする（何度でも可）。"""
    require(preflight(need_emulators=False))
    from juhacchu.db.engine import make_engine

    admin = make_engine(ADMIN_URL)
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as c:
        for role, (password, attr) in ROLES.items():
            exists = c.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": role})
            if exists.first() is None:
                c.execute(
                    text(f"CREATE ROLE {role} LOGIN NOSUPERUSER {attr} PASSWORD '{password}'")
                )
        c.execute(text("GRANT CONNECT ON DATABASE juhacchu TO juhacchu_migrator, juhacchu_app"))
        c.execute(text("GRANT CONNECT ON DATABASE juhacchu TO juhacchu_operator"))
        c.execute(text("REVOKE CREATE ON SCHEMA public FROM PUBLIC"))
        c.execute(text("GRANT USAGE, CREATE ON SCHEMA public TO juhacchu_migrator"))
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    admin.dispose()
    env = dict(os.environ)
    env["JUHACCHU_MIGRATOR_DATABASE_URL"] = URLS["juhacchu_migrator"]
    subprocess.run(
        ["alembic", "upgrade", "head"],
        check=True,
        cwd=BACKEND,
        env=env,
    )


def seed() -> None:
    require(preflight())
    os.environ.update(local_env())
    from juhacchu.adapters import build_summary_store
    from juhacchu.adapters.firebase_identity import FirebaseIdentityAdmin
    from juhacchu.db.engine import make_engine
    from juhacchu.settings import Settings
    from juhacchu.tenants.dev_seed import seed_dev

    settings = Settings()  # pyright: ignore[reportCallIssue]
    engine = make_engine(URLS["juhacchu_operator"])
    seed_dev(engine, FirebaseIdentityAdmin(""), build_summary_store(settings))
    print("seeded: sato / suzuki / takahashi @example.com (password123)")


def _migrated() -> bool:
    from juhacchu.db.engine import make_engine

    try:
        with make_engine(URLS["juhacchu_app"]).connect() as c:
            c.execute(text("SELECT 1 FROM orders LIMIT 1"))
        return True
    except Exception:
        return False


def sweep_forever(stop: threading.Event) -> None:
    while not stop.wait(60):
        try:
            httpx.post(f"http://127.0.0.1:{WORKER_PORT}/internal/sweep", timeout=30)
        except httpx.HTTPError as e:
            print(f"sweep failed: {e.__class__.__name__}", file=sys.stderr)


def run() -> None:
    problems = preflight()
    if not problems and not _migrated():
        problems.append(
            "DB schema (or juhacchu_app role): run `uv run python scripts/dev.py setup`"
        )
    require(problems)
    env = local_env()

    def serve(app: str, port: int) -> subprocess.Popen[bytes]:
        return subprocess.Popen(
            ["uvicorn", "--factory", app, "--host", "127.0.0.1", "--port", str(port)],
            cwd=BACKEND,
            env=env,
        )

    procs = [
        serve("juhacchu.main:worker_app", WORKER_PORT),
        serve("juhacchu.main:api_app", API_PORT),
    ]
    stop = threading.Event()
    threading.Thread(target=sweep_forever, args=(stop,), daemon=True).start()
    print(f"api http://127.0.0.1:{API_PORT}/api  worker http://127.0.0.1:{WORKER_PORT}")
    print("(Ctrl-C to stop)")
    try:
        while all(p.poll() is None for p in procs):
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            p.wait(timeout=10)


if __name__ == "__main__":
    command = sys.argv[1] if len(sys.argv) > 1 else "run"
    {"run": run, "setup": setup, "seed": seed}.get(
        command, lambda: sys.exit(f"unknown: {command}")
    )()
