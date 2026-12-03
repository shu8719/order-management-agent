import { useId } from 'react';
import type { OrderDetail, OrderReview, Product } from '../shared/data/data-source';
import type { LineDraft } from '../shared/domain/order-edit';
import {
  isReviewable,
  lineIssue,
  needsReplyDate,
  type LineIssue,
} from '../shared/domain/review-detail';
import { formatMonthDay } from '../shared/time/tokyo-time';
import './LinesTable.css';

type Line = OrderDetail['lines'][number];
type Candidate = Line['candidates'][number];

interface LinesTableProps {
  review: OrderReview;
  drafts: readonly LineDraft[];
  products: readonly Product[];
  editable: boolean;
  /** せりふにしなかった残りの理由 (表の下に並べ、行の強調とあわせて示す) */
  otherReasons: readonly string[];
  onChange: (draft: LineDraft) => void;
}

interface LineProps {
  line: Line;
  draft: LineDraft;
  review: OrderReview;
  products: readonly Product[];
  editable: boolean;
  onChange: (draft: LineDraft) => void;
}

const issueLabels = {
  unmatched: '品番が決まっていません',
  shortage: '在庫が足りません',
  'low-confidence': '読み取りの確信度が低めです',
} as const;

// その行の候補の在庫数 (在庫の行がある候補だけ) と、推奨の候補の「おすすめ」の札
function CandidateNote({ candidate }: { candidate: Candidate }) {
  return (
    <>
      {candidate.on_hand !== null && (
        <span className="candidate-card-stock">
          在庫 {candidate.on_hand.toLocaleString('ja-JP')}
        </span>
      )}
      {candidate.recommended && <span className="candidate-card-tag">おすすめ</span>}
    </>
  );
}

// 品番が決まらない行の候補 (最大 3 件)。ラジオボタンの集まりで、矢印キーで選べる (ネイティブの振る舞い)
function CandidateCards({ line, draft, onChange }: Omit<LineProps, 'products' | 'editable'>) {
  const name = useId();
  return (
    <fieldset className="candidate-cards">
      <legend className="candidate-cards-legend">{line.line_no}行目の品番の候補</legend>
      <div className="candidate-cards-list">
        {line.candidates.slice(0, 3).map((candidate) => {
          return (
            <label
              key={candidate.product_id}
              className="candidate-card"
              data-recommended={candidate.recommended}
            >
              <input
                className="candidate-card-input"
                type="radio"
                name={name}
                value={candidate.product_id}
                checked={draft.productId === candidate.product_id}
                onChange={() =>
                  onChange({
                    ...draft,
                    productId: candidate.product_id,
                    productCode: candidate.code,
                  })
                }
              />
              <span className="candidate-card-code">{candidate.code}</span>
              <span className="candidate-card-name">{candidate.name}</span>
              <CandidateNote candidate={candidate} />
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}

function ProductCell({ line, draft, products, editable, onChange }: LineProps) {
  const id = useId();
  const listId = useId();
  if (line.candidates.length > 0 || !editable) {
    return <span className="lines-code">{draft.productCode ?? '候補から選んでください'}</span>;
  }
  const unknown = draft.productId === null;
  return (
    <>
      <label htmlFor={id} className="visually-hidden">
        {line.line_no}行目の品番
      </label>
      <input
        id={id}
        className="input lines-input-code"
        list={listId}
        value={draft.productCode ?? ''}
        aria-invalid={unknown}
        onChange={(event) => {
          const code = event.currentTarget.value;
          const product = products.find((p) => p.code === code);
          onChange({ ...draft, productCode: code, productId: product?.id ?? null });
        }}
      />
      <datalist id={listId}>
        {products.map((p) => (
          <option key={p.id} value={p.code}>
            {p.name}
          </option>
        ))}
      </datalist>
    </>
  );
}

function toNumber(value: string): number | null {
  return value === '' ? null : Number(value);
}

function quantityText(draft: LineDraft): string {
  return `${draft.quantity ?? '—'}${draft.unit ?? ''}`;
}

function QuantityCell({ line, draft, editable, onChange }: LineProps) {
  const ids = { quantity: useId(), unit: useId() };
  if (!editable) return <span>{quantityText(draft)}</span>;
  return (
    <span className="lines-quantity">
      <label htmlFor={ids.quantity} className="visually-hidden">
        {line.line_no}行目の数量
      </label>
      <input
        id={ids.quantity}
        className="input lines-input-number"
        type="number"
        min={0}
        value={draft.quantity ?? ''}
        onChange={(event) => onChange({ ...draft, quantity: toNumber(event.currentTarget.value) })}
      />
      <label htmlFor={ids.unit} className="visually-hidden">
        {line.line_no}行目の単位
      </label>
      <input
        id={ids.unit}
        className="input lines-input-unit"
        value={draft.unit ?? ''}
        onChange={(event) => onChange({ ...draft, unit: event.currentTarget.value || null })}
      />
    </span>
  );
}

// 在庫が足りない明細の参考: 入荷予定と、その品目のほかの注文の仮引当
function IncomingInfo({ line, review }: LineProps) {
  const incoming = review.incoming[line.line_no];
  if (!incoming) return null;
  return (
    <ul className="lines-incoming">
      {incoming.arrivals.map((arrival) => (
        <li key={arrival.date}>
          入荷予定 <time dateTime={arrival.date}>{formatMonthDay(arrival.date)}</time>・
          {arrival.quantity.toLocaleString('ja-JP')}
        </li>
      ))}
      <li>仮引当 {incoming.provisional.toLocaleString('ja-JP')}</li>
    </ul>
  );
}

// 回答納期を人が決める明細 (在庫係の結果が short・no_inventory_info・too_late・no_lead_time) の回答納期
function ReplyDateField({ line, draft, editable, onChange }: LineProps) {
  const id = useId();
  return (
    <div className="lines-reply-date">
      <label htmlFor={id}>{line.line_no}行目の回答納期</label>
      {editable ? (
        <input
          id={id}
          className="input"
          type="date"
          value={draft.replyDate ?? ''}
          onChange={(event) => onChange({ ...draft, replyDate: event.currentTarget.value || null })}
        />
      ) : (
        <output id={id}>{draft.replyDate ?? '未定'}</output>
      )}
    </div>
  );
}

// 明細の品目の在庫数 (在庫の行がある品目だけ)
function LineStock({ line }: { line: Line }) {
  if (!line.stock) return null;
  return <span className="lines-stock">在庫 {line.stock.on_hand.toLocaleString('ja-JP')}</span>;
}

// 引当の数。在庫が足りず在庫係が引き当てなかった明細 (short) は 0
function allocatedText(line: Line): string {
  if (line.allocated_quantity !== null) return String(line.allocated_quantity);
  return line.allocation_outcome === 'short' ? '0' : '—';
}

function confidenceText(line: Line): string {
  const values = Object.values(line.confidence);
  return values.length === 0 ? '—' : `${Math.round(Math.min(...values) * 100)}%`;
}

function NameCell({ line, draft, editable, onChange }: LineProps) {
  const id = useId();
  if (!editable) return <span>{draft.rawName}</span>;
  return (
    <>
      <label htmlFor={id} className="visually-hidden">
        {line.line_no}行目の品名
      </label>
      <input
        id={id}
        className="input lines-input-name"
        value={draft.rawName}
        onChange={(event) => onChange({ ...draft, rawName: event.currentTarget.value })}
      />
    </>
  );
}

function IssueNote({ issue }: { issue: LineIssue | null }) {
  return issue ? <span className="lines-issue">{issueLabels[issue]}</span> : null;
}

// 在庫数 (在庫の行がある品目)・引当の数と、在庫が足りない明細の入荷予定・仮引当、
// 回答納期を人が決める明細の回答納期 (確認できる注文だけ)
function AllocationCell(props: LineProps & { issue: LineIssue | null }) {
  const { line, draft, issue, review } = props;
  const askDate = isReviewable(review.detail.status) && needsReplyDate(line);
  return (
    <td>
      <LineStock line={line} />
      <span className="lines-allocation">
        引当 {allocatedText(line)} / {draft.quantity ?? '—'}
      </span>
      {issue === 'shortage' && <IncomingInfo {...props} />}
      {askDate && <ReplyDateField {...props} />}
    </td>
  );
}

// 品番が決まらない行の、候補のカードの行 (直せる役割だけ)
function CandidatesRow(props: LineProps & { issue: LineIssue | null }) {
  if (props.line.candidates.length === 0 || !props.editable) return null;
  return (
    <tr className="lines-candidates-row" data-issue={props.issue ?? undefined}>
      <td colSpan={6}>
        <CandidateCards {...props} />
      </td>
    </tr>
  );
}

function LineRows(props: LineProps) {
  const issue = lineIssue(props.line, props.review.detail.status);
  return (
    <>
      <tr className="lines-row" data-issue={issue ?? undefined}>
        <th scope="row" className="lines-no">
          {props.line.line_no}
        </th>
        <td>
          <NameCell {...props} />
          <IssueNote issue={issue} />
        </td>
        <td>
          <ProductCell {...props} />
        </td>
        <td>
          <QuantityCell {...props} />
        </td>
        <AllocationCell {...props} issue={issue} />
        <td className="lines-numeric">{confidenceText(props.line)}</td>
      </tr>
      <CandidatesRow {...props} issue={issue} />
    </>
  );
}

/**
 * 明細の表 (品名 (読取)・品番・数量・在庫・引当・確信度)。確認が必要な行を強調する。
 * 品番が決まらない行は候補のカードから選び、数量と品番はその場で直せる。
 */
export function LinesTable({
  review,
  drafts,
  products,
  editable,
  otherReasons,
  onChange,
}: LinesTableProps) {
  return (
    <div className="l-reel lines-table-scroll">
      <table className="data-table lines-table">
        <caption className="visually-hidden">明細</caption>
        <thead>
          <tr>
            <th scope="col">#</th>
            <th scope="col">品名（読取）</th>
            <th scope="col">品番</th>
            <th scope="col">数量</th>
            <th scope="col">在庫・引当</th>
            <th scope="col">確信度</th>
          </tr>
        </thead>
        <tbody>
          {review.detail.lines.map((line) => {
            const draft = drafts.find((d) => d.lineNo === line.line_no);
            if (!draft) return null;
            return (
              <LineRows
                key={line.line_no}
                line={line}
                draft={draft}
                review={review}
                products={products}
                editable={editable}
                onChange={onChange}
              />
            );
          })}
        </tbody>
        {otherReasons.length > 0 && (
          <tfoot>
            <tr>
              <td colSpan={6}>
                <ul className="lines-other-reasons">
                  {otherReasons.map((reason) => (
                    <li key={reason}>{reason}</li>
                  ))}
                </ul>
              </td>
            </tr>
          </tfoot>
        )}
      </table>
    </div>
  );
}
