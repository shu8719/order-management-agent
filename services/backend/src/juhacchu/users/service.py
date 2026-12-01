"""利用者の招待と停止（設計書11章「利用停止を即座に効かせる」）。

認可は `users.role` の行を正とし、トークンのクレームと食い違うと 403 になる。そのため
役割を決めるときは、必ず Firebase のクレームと `users` の行を一緒に更新する。
"""

from uuid import UUID

from sqlalchemy import Engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from juhacchu.auth.principal import Role, parse_role
from juhacchu.contract.api_schemas import UserOut
from juhacchu.contract.firestore_docs import MemberDoc
from juhacchu.db.engine import tenant_session
from juhacchu.db.models import User
from juhacchu.ports import IdentityAdmin, SummaryStore


class UserNotFound(Exception):
    """この会社に、その利用者はいない（他社の利用者も同じ扱い）。"""


class UserConflict(Exception):
    """招待できない（停止中の利用者、または別の会社が使っているアカウント）。"""


class LastAdminError(Exception):
    """会社に残る有効な admin が、停止する本人だけになる。"""


class ExternalServiceError(Exception):
    """Firebase・Firestore への反映に失敗した。各操作は冪等なので再実行できる。"""


def _out(user: User) -> UserOut:
    role = parse_role(user.role)
    if role is None:
        raise RuntimeError(f"unexpected role in users row: {user.role!r}")
    return UserOut(
        uid=user.id,
        email=user.email,
        role=role,
        display_name=user.display_name,
        active=user.active,
    )


def _lock_active_admins(session: Session) -> list[str]:
    """有効な admin の行を id 順にロックして uid を返す。

    招待（降格）と停止はどちらも最初にこれを呼ぶ。同じ順でロックするので、互いに止め合う
    デッドロックにならず、「最後の admin」の判定が同時の操作と競合しない。
    """
    return list(
        session.scalars(
            select(User.id)
            .where(User.role == "admin", User.active.is_(True))
            .order_by(User.id)
            .with_for_update()
        )
    )


def invite_user(
    session: Session,
    identity: IdentityAdmin,
    summaries: SummaryStore,
    *,
    tenant_id: UUID,
    email: str,
    role: Role,
    display_name: str,
) -> UserOut:
    """会社の利用者を作る（同じメールなら役割と表示名を更新する）。

    `session` は `tenant_session`（呼び出し側が commit する）。DB の行を先に書き、失敗しても
    他社のクレームには触れない。外部への反映が失敗したら例外にし、行の変更は rollback される。
    """
    email = email.strip().lower()
    admins = _lock_active_admins(session)
    # 対象の行もロックする（同時の停止と、members への書き込みが前後しないように）
    user = session.scalar(
        select(User)
        .where(User.email == email)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if user is not None:
        if not user.active:
            raise UserConflict("user is deactivated")
        if user.role == "admin" and role != "admin" and not [a for a in admins if a != user.id]:
            raise LastAdminError(user.id)
        user.role = role
        user.display_name = display_name
        session.flush()
    else:
        try:
            uid = identity.create_or_get_user(email, display_name)
        except Exception as e:
            raise ExternalServiceError("identity create failed") from e
        user = User(
            id=uid,
            tenant_id=tenant_id,
            email=email,
            role=role,
            display_name=display_name,
            active=True,
        )
        try:
            with session.begin_nested():
                session.add(user)
        except IntegrityError as e:
            # 同じ uid を別の会社が使っている。クレームは書き換えない。
            raise UserConflict("account already belongs to another company") from e
    try:
        identity.set_claims(user.id, tenant_id, role)
        identity.send_password_setup(email)
        summaries.put_member(tenant_id, user.id, MemberDoc(active=True, role=role))
    except Exception as e:
        raise ExternalServiceError("invite side effects failed") from e
    return _out(user)


def deactivate_user(
    engine: Engine,
    identity: IdentityAdmin,
    summaries: SummaryStore,
    *,
    tenant_id: UUID,
    uid: str,
) -> UserOut:
    """(1) users.active=false を commit（API は即座に止まる）→ (2) members → (3) Firebase。

    (2)(3) が失敗したら ExternalServiceError。再実行で揃う（各操作は冪等）。
    """
    with tenant_session(engine, tenant_id) as session:
        admins = _lock_active_admins(session)
        user = session.get(User, uid, with_for_update=True, populate_existing=True)
        if user is None:
            raise UserNotFound(uid)
        if user.role == "admin" and user.active and not [a for a in admins if a != uid]:
            raise LastAdminError(uid)
        user.active = False
        out = _out(user)
    try:
        summaries.put_member(tenant_id, uid, MemberDoc(active=False, role=out.role))
        identity.disable_and_revoke(uid)
    except Exception as e:
        raise ExternalServiceError("deactivation side effects failed") from e
    return out
