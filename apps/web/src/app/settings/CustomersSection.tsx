import { useId, useState, type SubmitEvent } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import type { Customer } from '../shared/data/data-source';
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
          <th scope="col">名前</th>
          <th scope="col">注文を受けるメールアドレス</th>
        </tr>
      </thead>
      <tbody>
        {customers.map((customer) => (
          <tr key={customer.id}>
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

function AddCustomerForm({
  customers,
  onAdded,
}: {
  customers: readonly Customer[];
  onAdded: (next: readonly Customer[]) => void;
}) {
  const dataSource = useDataSource();
  const ids = { name: useId(), email: useId(), error: useId() };
  const [name, setName] = useState('');
  const [email, setEmail] = useState('');
  const { saving, saved, save, edited } = useSaving();
  const duplicate = customers.some((customer) => customer.name === name.trim());

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    if (duplicate || name.trim() === '') return;
    const customer: Customer = {
      id: `customer-${crypto.randomUUID()}`,
      code: `C${String(customers.length + 1).padStart(3, '0')}`,
      name: name.trim(),
      email: email.trim() || null,
      fax: null,
    };
    void save(async () => {
      onAdded(await dataSource.putCustomers([...customers, customer]));
      setName('');
      setEmail('');
    });
  }

  return (
    <form className="settings-form" onSubmit={handleSubmit}>
      <div className="settings-inline-form">
        <div className="settings-field">
          <label htmlFor={ids.name}>取引先の名前</label>
          <input
            id={ids.name}
            className="input"
            type="text"
            required
            value={name}
            aria-invalid={duplicate}
            aria-describedby={duplicate ? ids.error : undefined}
            onChange={(event) => {
              setName(event.currentTarget.value);
              edited();
            }}
          />
          {duplicate && (
            <p id={ids.error} className="settings-error">
              同じ名前の取引先があります
            </p>
          )}
        </div>
        <div className="settings-field">
          <label htmlFor={ids.email}>注文を受けるメールアドレス</label>
          <input
            id={ids.email}
            className="input"
            type="email"
            value={email}
            onChange={(event) => setEmail(event.currentTarget.value)}
          />
        </div>
      </div>
      <SaveActions
        saved={saved}
        disabled={saving || duplicate}
        label="取引先を追加"
        message="追加しました"
      />
    </form>
  );
}

/** 取引先。admin は足せて、ほかの役割は見るだけ */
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
