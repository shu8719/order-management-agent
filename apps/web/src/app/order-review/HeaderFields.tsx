import { useId, type ReactNode } from 'react';
import type { CustomerRef, HeaderField, OrderReview } from '../shared/data/data-source';
import type { HeaderDraft } from '../shared/domain/order-edit';
import { formatTokyoDateTime } from '../shared/time/tokyo-time';
import './HeaderFields.css';

interface HeaderFieldsProps {
  review: OrderReview;
  draft: HeaderDraft;
  customers: readonly CustomerRef[];
  editable: boolean;
  onChange: (draft: HeaderDraft) => void;
}

function Confidence({ value }: { value: number | undefined }) {
  if (value === undefined) return null;
  return (
    <span className="header-field-confidence" data-low={value < 0.8}>
      確信度 {Math.round(value * 100)}%
    </span>
  );
}

interface FieldProps {
  label: string;
  confidence: number | undefined;
  /** 入力欄 (または表示) を、label と結び付ける id を受け取って作る */
  children: (id: string) => ReactNode;
}

function Field({ label, confidence, children }: FieldProps) {
  const id = useId();
  return (
    <div className="header-field">
      <label htmlFor={id}>{label}</label>
      {children(id)}
      <Confidence value={confidence} />
    </div>
  );
}

interface TextValueProps {
  id: string;
  value: string | null;
  editable: boolean;
  type?: 'text' | 'date';
  onChange: (value: string | null) => void;
}

// 直せるときは入力欄、見るだけのときは値の表示 (空は —)
function TextValue({ id, value, editable, type = 'text', onChange }: TextValueProps) {
  if (!editable) return <output id={id}>{value ?? '—'}</output>;
  return (
    <input
      id={id}
      className="input"
      type={type}
      value={value ?? ''}
      onChange={(event) => onChange(event.currentTarget.value || null)}
    />
  );
}

interface CustomerValueProps {
  id: string;
  value: string | null;
  customers: readonly CustomerRef[];
  fallbackName: string;
  editable: boolean;
  onChange: (value: string | null) => void;
}

function CustomerValue({
  id,
  value,
  customers,
  fallbackName,
  editable,
  onChange,
}: CustomerValueProps) {
  if (!editable) {
    return <output id={id}>{customers.find((c) => c.id === value)?.name ?? fallbackName}</output>;
  }
  return (
    <select
      id={id}
      className="input"
      value={value ?? ''}
      onChange={(event) => onChange(event.currentTarget.value || null)}
    >
      <option value="">選んでください</option>
      {customers.map((customer) => (
        <option key={customer.id} value={customer.id}>
          {customer.name}
        </option>
      ))}
    </select>
  );
}

function confidenceOf(review: OrderReview, field: HeaderField): number | undefined {
  return review.headerConfidence[field];
}

/** 取引先・注文番号・希望納期・受信日時と、それぞれの確信度。approver・admin は取引先・注文番号・希望納期を直せる。 */
export function HeaderFields({ review, draft, customers, editable, onChange }: HeaderFieldsProps) {
  return (
    <fieldset className="header-fields">
      <legend className="visually-hidden">注文の項目</legend>
      <Field label="取引先" confidence={confidenceOf(review, 'customer')}>
        {(id) => (
          <CustomerValue
            id={id}
            value={draft.customerId}
            customers={customers}
            fallbackName={review.detail.customer?.name ?? '—'}
            editable={editable}
            onChange={(customerId) => onChange({ ...draft, customerId })}
          />
        )}
      </Field>
      <Field label="注文番号" confidence={confidenceOf(review, 'orderNumber')}>
        {(id) => (
          <TextValue
            id={id}
            value={draft.orderNumber}
            editable={editable}
            onChange={(orderNumber) => onChange({ ...draft, orderNumber })}
          />
        )}
      </Field>
      <Field label="希望納期" confidence={confidenceOf(review, 'requestedDate')}>
        {(id) => (
          <TextValue
            id={id}
            type="date"
            value={draft.requestedDate}
            editable={editable}
            onChange={(requestedDate) => onChange({ ...draft, requestedDate })}
          />
        )}
      </Field>
      <Field label="受信日時" confidence={confidenceOf(review, 'receivedAt')}>
        {(id) => (
          <output id={id}>
            {review.receivedAt === null ? (
              '不明'
            ) : (
              <time dateTime={review.receivedAt}>{formatTokyoDateTime(review.receivedAt)}</time>
            )}
          </output>
        )}
      </Field>
    </fieldset>
  );
}
