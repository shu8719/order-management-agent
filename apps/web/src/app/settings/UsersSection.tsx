import { useId, useState, type SubmitEvent } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import { InviteError, LastAdminError, type Role, type User } from '../shared/data/data-source';
import { forbiddenMessageOf } from '../shared/ui/forbidden-message';
import { roleLabels } from '../shared/ui/role-labels';
import { SaveActions, SettingsSection } from './SettingsSection';
import { useSaving } from './use-saving';

const roles: readonly Role[] = ['admin', 'approver', 'viewer'];

const note =
  '管理者は設定と品番マスタ・在庫を変えられ、受注担当は注文を承認でき、閲覧者は見るだけです。';

function UserRow({
  user,
  editable,
  onStop,
}: {
  user: User;
  editable: boolean;
  onStop: (user: User) => void;
}) {
  return (
    <tr>
      <th scope="row">{user.display_name}</th>
      <td className="settings-email">{user.email}</td>
      <td>{roleLabels[user.role]}</td>
      <td>
        <span className="settings-user-state" data-active={user.active}>
          {user.active ? '有効' : '停止中'}
        </span>
      </td>
      {editable && (
        <td>
          {user.active && (
            <button type="button" className="button button-secondary" onClick={() => onStop(user)}>
              <span className="visually-hidden">{user.display_name}を</span>停止
            </button>
          )}
        </td>
      )}
    </tr>
  );
}

function UserTable({
  users,
  editable,
  onStop,
}: {
  users: readonly User[];
  editable: boolean;
  onStop: (user: User) => void;
}) {
  return (
    <table className="data-table settings-table">
      <caption className="visually-hidden">利用者の一覧</caption>
      <thead>
        <tr>
          <th scope="col">名前</th>
          <th scope="col">メールアドレス</th>
          <th scope="col">役割</th>
          <th scope="col">状態</th>
          {editable && (
            <th scope="col">
              <span className="visually-hidden">操作</span>
            </th>
          )}
        </tr>
      </thead>
      <tbody>
        {users.map((user) => (
          <UserRow key={user.uid} user={user} editable={editable} onStop={onStop} />
        ))}
      </tbody>
    </table>
  );
}

const inviteErrorMessages: Record<InviteError['code'], string> = {
  conflict: 'このメールアドレスはすでに登録されています',
  upstream_failure: '招待を送れませんでした。しばらくしてからもう一度お試しください',
};

// 招待を断られたときの文。ほかの失敗は、役割が足りないとき (403) の文か、投げ直す
function inviteErrorMessage(error: unknown): string {
  if (error instanceof InviteError) return inviteErrorMessages[error.code];
  return forbiddenMessageOf(error);
}

function InviteForm({ onInvited }: { onInvited: (user: User) => void }) {
  const dataSource = useDataSource();
  const titleId = useId();
  const ids = { name: useId(), email: useId(), role: useId() };
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<Role>('viewer');
  const { saving, saved, error, save, edited } = useSaving(inviteErrorMessage);

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    void save(async () => {
      onInvited(
        await dataSource.inviteUser({ display_name: name.trim(), email: email.trim(), role }),
      );
      setName('');
      setEmail('');
    });
  }

  return (
    <form className="settings-form" aria-labelledby={titleId} onSubmit={handleSubmit}>
      <h3 id={titleId} className="settings-subtitle">
        利用者を招待
      </h3>
      <div className="settings-inline-form">
        <div className="settings-field">
          <label htmlFor={ids.name}>名前</label>
          <input
            id={ids.name}
            className="input"
            type="text"
            required
            value={name}
            onChange={(event) => {
              setName(event.currentTarget.value);
              edited();
            }}
          />
        </div>
        <div className="settings-field">
          <label htmlFor={ids.email}>メールアドレス</label>
          <input
            id={ids.email}
            className="input"
            type="email"
            required
            autoComplete="off"
            value={email}
            onChange={(event) => {
              setEmail(event.currentTarget.value);
              edited();
            }}
          />
        </div>
        <div className="settings-field">
          <label htmlFor={ids.role}>役割</label>
          <select
            id={ids.role}
            className="input"
            value={role}
            onChange={(event) => setRole(event.currentTarget.value as Role)}
          >
            {roles.map((value) => (
              <option key={value} value={value}>
                {roleLabels[value]}
              </option>
            ))}
          </select>
        </div>
      </div>
      <SaveActions
        saved={saved}
        error={error}
        disabled={saving}
        label="招待する"
        message="招待しました"
      />
    </form>
  );
}

/** 利用者の一覧、招待と停止。招待と停止は admin のみ */
export function UsersSection({
  initial,
  editable,
}: {
  initial: readonly User[];
  editable: boolean;
}) {
  const dataSource = useDataSource();
  const [users, setUsers] = useState(initial);
  const [error, setError] = useState<string | null>(null);

  async function stop(user: User) {
    setError(null);
    try {
      const stopped = await dataSource.deactivateUser(user.uid);
      setUsers((current) => current.map((u) => (u.uid === stopped.uid ? stopped : u)));
    } catch (caught) {
      setError(
        caught instanceof LastAdminError
          ? '最後の管理者は停止できません'
          : forbiddenMessageOf(caught),
      );
    }
  }

  return (
    <SettingsSection title="利用者" note={note} wide>
      <UserTable users={users} editable={editable} onStop={(user) => void stop(user)} />
      <p className="settings-error" role="alert">
        {error ?? ''}
      </p>
      {editable && <InviteForm onInvited={(user) => setUsers((current) => [...current, user])} />}
    </SettingsSection>
  );
}
