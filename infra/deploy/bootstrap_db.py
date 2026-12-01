"""Cloud SQL の DB ユーザー・拡張・権限を整える（setup.sh から、postgres で Auth Proxy 越しに実行）。

何度実行してもよい。パスワードは環境変数から受け取り、表示しない。

- juhacchu_migrator: テーブルの持ち主。マイグレーションはこのユーザーで直接ログインして実行する
  （postgres などから SET ROLE しない。tenants の SELECT ポリシー `session_user <> current_user`
  は、migrator のメンバーが SET ROLE すると全社の行を見せてしまうため）。
- juhacchu_app: api・worker。BYPASSRLS なし、public に CREATE なし、migrator のメンバーではない。
- juhacchu_operator: BYPASSRLS（手元の CLI のみ）。Cloud SQL で作れるかをここで確かめる。

ユーザーは CREATE ROLE で作る（gcloud sql users create で作ると cloudsqlsuperuser のメンバーに
なり、CREATEROLE・CREATEDB を持つロールに SET ROLE できてしまう）。
"""

import os
import sys

import psycopg
from psycopg import sql

ROLES = {
    "juhacchu_migrator": ("MIGRATOR_PASSWORD", "NOBYPASSRLS"),
    "juhacchu_app": ("APP_PASSWORD", "NOBYPASSRLS"),
    "juhacchu_operator": ("OPERATOR_PASSWORD", "BYPASSRLS"),
}


def _url(name: str, db: str | None = None) -> str:
    url = os.environ[name].replace("postgresql+psycopg://", "postgresql://")
    return url if db is None else url.rsplit("/", 1)[0] + "/" + db


def ensure_role(cur: psycopg.Cursor[tuple[object, ...]], role: str, password: str, rls: str) -> str:
    """ロールがなければ作る。あれば変えない（Cloud SQL の postgres は、SUPERUSER などの属性を
    含む ALTER ROLE ができない）。属性は main の確かめで見る。"""
    cur.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,))
    if cur.fetchone():
        return f"exists {role}"
    stmt = sql.SQL("CREATE ROLE {} WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE {} PASSWORD {}")
    try:
        cur.execute(stmt.format(sql.Identifier(role), sql.SQL(rls), sql.Literal(password)))
        return f"created {role} ({rls})"
    except psycopg.errors.InsufficientPrivilege as e:
        if rls != "BYPASSRLS":
            raise
        # BYPASSRLS を付けられない。属性なしで作り、呼び出し側に知らせる。
        cur.connection.rollback()
        cur.execute(stmt.format(sql.Identifier(role), sql.SQL("NOBYPASSRLS"), sql.Literal(password)))
        return f"created {role} WITHOUT BYPASSRLS ({e.diag.message_primary})"


def main() -> int:
    with psycopg.connect(_url("ADMIN_DATABASE_URL"), autocommit=False) as conn:
        cur = conn.cursor()
        # PG16+: CREATE ROLE した側に、作ったロールへの SET・INHERIT を自動で付けない
        cur.execute("SET createrole_self_grant = ''")
        conn.commit()
        for role, (env, rls) in ROLES.items():
            print(ensure_role(cur, role, os.environ[env], rls))
            conn.commit()

        db = conn.info.dbname
        cur.execute(
            sql.SQL("GRANT CONNECT ON DATABASE {} TO juhacchu_migrator, juhacchu_app, juhacchu_operator").format(
                sql.Identifier(db)
            )
        )
        cur.execute("REVOKE CREATE ON SCHEMA public FROM PUBLIC")
        cur.execute("GRANT USAGE, CREATE ON SCHEMA public TO juhacchu_migrator")
        cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.commit()

        # 確かめる（app が強くなっていないこと）
        cur.execute(
            """
            SELECT r.rolname, r.rolbypassrls, r.rolsuper, r.rolcreaterole,
                   has_schema_privilege(r.rolname, 'public', 'CREATE') AS can_create,
                   pg_has_role(r.rolname, 'juhacchu_migrator', 'MEMBER') AS in_migrator,
                   pg_has_role(r.rolname, 'cloudsqlsuperuser', 'MEMBER') AS in_cloudsqlsuperuser
            FROM pg_roles r WHERE r.rolname LIKE 'juhacchu_%' ORDER BY r.rolname
            """
        )
        rows = cur.fetchall()
        print("role | bypassrls | super | createrole | create_on_public | in_migrator | in_cloudsqlsuperuser")
        for row in rows:
            print(" | ".join(str(v) for v in row))
        cur.execute(
            """
            SELECT m.rolname, a.admin_option, a.inherit_option, a.set_option
            FROM pg_auth_members a JOIN pg_roles r ON r.oid = a.roleid
            JOIN pg_roles m ON m.oid = a.member WHERE r.rolname = 'juhacchu_migrator'
            """
        )
        print("members of juhacchu_migrator (member, admin, inherit, set):", cur.fetchall())
        cur.execute("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        print("vector extension:", cur.fetchone())

        app = next(r for r in rows if r[0] == "juhacchu_app")
        if app[1] or app[2] or app[3] or app[4] or app[5] or app[6]:
            print("juhacchu_app has more privilege than allowed", file=sys.stderr)
            return 1
        operator = next(r for r in rows if r[0] == "juhacchu_operator")
        if not operator[1]:
            print("WARNING: juhacchu_operator has no BYPASSRLS", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
