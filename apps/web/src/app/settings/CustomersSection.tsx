import { useId, useRef, useState, type SubmitEvent } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import { ForbiddenError, InvalidRowsError, type Customer } from '../shared/data/data-source';
import { customerFieldLabels, rowErrorLines } from '../shared/domain/row-errors';
import { forbiddenMessage } from '../shared/ui/forbidden-message';
import { customerDuplicatesOf, newCustomerOf, type CustomerFields } from './settings-form';
import { SaveActions, SettingsSection } from './SettingsSection';
import { useSaving } from './use-saving';

const note =
  '注文書の取引先は、この一覧から選びます。メールアドレスは、メールで届いた注文書の取引先を決めるのに使います。';

function CustomerTable({ customers }: { customers: readonly Customer[] }) {
  return (
    <table className="data-table settings-table">
      <caption className="visually-hidden">取引先の一覧</caption>
      <thead>
        <tr>
          <th scope="col">コード</th>
          <th scope="col">名前</th>
          <th scope="col">注文を受けるメールアドレス</th>
        </tr>
      </thead>
      <tbody>
        {customers.map((customer) => (
          <tr key={customer.id}>
            <td>{customer.code}</td>
            <td>{customer.name}</td>
            <td className="settings-email">
              {customer.email ?? <span className="settings-none">なし</span>}
            </td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

interface TextFieldProps {
  label: string;
  value: string;
  type: 'text' | 'email';
  required: boolean;
  /** 一覧と重なったときの文 (重ならなければ null) */
  duplicateMessage: string | null;
  onChange: (value: string) => void;
}

// 取引先の入力欄。一覧と重なる値なら aria-invalid にし、文を説明として結び付ける
function TextField({ label, value, type, required, duplicateMessage, onChange }: TextFieldProps) {
  const id = useId();
  const errorId = useId();
  const invalid = duplicateMessage !== null;
  return (
    <div className="settings-field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        className="input"
        type={type}
        required={required}
        autoComplete="off"
        value={value}
        aria-invalid={invalid}
        aria-describedby={invalid ? errorId : undefined}
        onChange={(event) => onChange(event.currentTarget.value)}
      />
      {invalid && (
        <p id={errorId} className="settings-error">
          {duplicateMessage}
        </p>
      )}
    </div>
  );
}

const emptyFields: CustomerFields = { code: '', name: '', email: '' };

const retryMessage = '保存できませんでした。しばらくしてからもう一度お試しください';

// 足せなかったときの文。断られた行 (422) は項目ごとの文、役割が足りなければ「この操作の権限がありません」、
// ほか (行の分からない 422 を含む) は、もう一度試すよう知らせる (処理しない拒否にしない)
function failureMessage(error: unknown, sent: readonly unknown[]): string {
  if (error instanceof InvalidRowsError && error.rows.length > 0) {
    return rowErrorLines(error, customerFieldLabels, sent).join('。');
  }
  if (error instanceof ForbiddenError) return forbiddenMessage;
  console.error(error);
  return retryMessage;
}

function AddCustomerForm({
  customers,
  onAdded,
}: {
  customers: readonly Customer[];
  onAdded: (next: readonly Customer[]) => void;
}) {
  const dataSource = useDataSource();
  const [fields, setFields] = useState(emptyFields);
  // 送った行 (断られた行の文を作るのに使う)
  const sent = useRef<readonly unknown[]>([]);
  const { saving, saved, error, save, edited } = useSaving((caught) =>
    failureMessage(caught, sent.current),
  );
  const duplicates = customerDuplicatesOf(customers, fields);

  function change(key: keyof CustomerFields) {
    return (value: string) => {
      setFields({ ...fields, [key]: value });
      edited();
    };
  }

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    const customer = newCustomerOf(customers, fields);
    if (!customer) return;
    sent.current = [customer];
    // backend はコードで入れるか更新し、送らなかった取引先を消さないので、足す 1 件だけを送る
    void save(async () => {
      onAdded(await dataSource.putCustomers([customer]));
      setFields(emptyFields);
    });
  }

  return (
    <form className="settings-form" onSubmit={handleSubmit}>
      <div className="settings-inline-form">
        <TextField
          label="取引先コード"
          type="text"
          required
          value={fields.code}
          duplicateMessage={duplicates.code ? '同じコードの取引先があります' : null}
          onChange={change('code')}
        />
        <TextField
          label="取引先の名前"
          type="text"
          required
          value={fields.name}
          duplicateMessage={duplicates.name ? '同じ名前の取引先があります' : null}
          onChange={change('name')}
        />
        <TextField
          label="注文を受けるメールアドレス"
          type="email"
          required={false}
          duplicateMessage={null}
          value={fields.email}
          onChange={change('email')}
        />
      </div>
      <SaveActions
        saved={saved}
        error={error}
        disabled={saving || duplicates.code || duplicates.name}
        label="取引先を追加"
        message="追加しました"
      />
    </form>
  );
}

/** 取引先 (コード・名前・メールアドレス)。admin は足せて、ほかの役割は見るだけ。コードは一覧の中で重ならない */
export function CustomersSection({
  initial,
  editable,
}: {
  initial: readonly Customer[];
  editable: boolean;
}) {
  const [customers, setCustomers] = useState(initial);
  return (
    <SettingsSection title="取引先" note={note}>
      <CustomerTable customers={customers} />
      {editable && <AddCustomerForm customers={customers} onAdded={setCustomers} />}
    </SettingsSection>
  );
}
