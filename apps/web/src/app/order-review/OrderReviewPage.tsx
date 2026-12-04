import { useEffect, useState, type SubmitEvent } from 'react';
import { useParams } from 'react-router';
import { useDataSource } from '../shared/data/data-source-context';
import {
  ForbiddenError,
  InvalidEditError,
  OrderStateError,
  VersionConflictError,
  type ApproveResult,
  type CustomerRef,
  type DataSource,
  type OrderReview,
  type Product,
} from '../shared/data/data-source';
import { agentIds, type AgentId } from '../shared/domain/agent-state';
import {
  approvalButton,
  blankFieldsMessage,
  changesOf,
  editsOf,
  type LineDraft,
  type OrderDraft,
} from '../shared/domain/order-edit';
import { lineIssue, speechOf } from '../shared/domain/review-detail';
import { forbiddenMessage } from '../shared/ui/forbidden-message';
import { HeaderFields } from './HeaderFields';
import { LinesTable } from './LinesTable';
import './OrderReviewPage.css';
import { OriginalViewer } from './OriginalViewer';
import { ReviewActions } from './ReviewActions';
import { draftOf } from './review-draft';
import { ReviewSpeech } from './ReviewSpeech';
import { StageProgress } from './StageProgress';

const outcomeMessages: Record<ApproveResult['outcome'], string> = {
  resumed: '承認しました。次の段階から再開します',
  confirmed: '承認しました。確定しました',
  recomputing: '直した内容でやり直します。結果が出たら、もう一度承認してください',
};

// 操作を断られたときの文。ほかの失敗は投げ直す
function failureMessage(error: unknown): string {
  if (error instanceof VersionConflictError) return 'ほかの担当者が先に更新しました';
  if (error instanceof OrderStateError) return 'この注文は今の状態では操作できません';
  if (error instanceof InvalidEditError) {
    return '直した内容を受け付けられませんでした。空の欄がないか確かめてください';
  }
  if (error instanceof ForbiddenError) return forbiddenMessage;
  throw error;
}

interface Loaded {
  readonly review: OrderReview;
  readonly draft: OrderDraft;
  readonly original: OrderDraft;
}

type Load =
  | { readonly kind: 'loading' }
  | { readonly kind: 'missing' }
  | ({ readonly kind: 'ready' } & Loaded);

function loaded(review: OrderReview): Load {
  const original = draftOf(review.detail);
  return { kind: 'ready', review, draft: original, original };
}

// 注文の確認画面の内容と、取引先・品番マスタを読む。reload で最新の内容を読み直す
function useOrderReview(dataSource: DataSource, id: string) {
  const [load, setLoad] = useState<Load>({ kind: 'loading' });
  const [catalog, setCatalog] = useState<{
    customers: readonly CustomerRef[];
    products: readonly Product[];
  }>({
    customers: [],
    products: [],
  });
  const [generation, setGeneration] = useState(0);

  useEffect(() => {
    let active = true;
    dataSource.getOrderReview(id).then(
      (review) => active && setLoad(loaded(review)),
      () => active && setLoad({ kind: 'missing' }),
    );
    return () => {
      active = false;
    };
  }, [dataSource, id, generation]);

  useEffect(() => {
    let active = true;
    void Promise.all([dataSource.listCustomers(), dataSource.listProducts()]).then(
      ([customers, products]) => {
        if (active) setCatalog({ customers, products });
      },
    );
    return () => {
      active = false;
    };
  }, [dataSource]);

  return { load, setLoad, catalog, reload: () => setGeneration((n) => n + 1) };
}

const editableStatuses = new Set(['needs_review', 'awaiting_approval']);

function stoppedAgent(stage: OrderReview['detail']['stage']): AgentId | null {
  return agentIds.find((agent) => agent === stage) ?? null;
}

// 回答の下書きは、回答係が作り終えた注文 (stage done) でだけ出す。それより前は、やり直しの前の
// 古い下書きが残っていても出さない (直した回答納期・注文番号と合わない文面を見せない)
function ReplyDraft({ review }: { review: OrderReview }) {
  const text = review.detail.stage === 'done' ? review.detail.reply_draft : null;
  return (
    <section className="reply-draft" aria-labelledby="reply-draft-title">
      <h3 id="reply-draft-title" className="reply-draft-title">
        回答の下書き
      </h3>
      {text ? (
        <p className="reply-draft-text">{text}</p>
      ) : (
        <p className="reply-draft-note">回答の下書きは、承認したあとに回答係が作ります</p>
      )}
    </section>
  );
}

// 操作 (承認・差し戻し・再実行) があるか。approver・admin で、確認待ちか失敗の注文だけ (失敗の注文は再実行と差し戻し)
function hasActions(status: OrderReview['detail']['status'], canOperate: boolean): boolean {
  return canOperate && (editableStatuses.has(status) || status === 'failed');
}

// 止まった係のせりふ (needs_review) と、失敗の理由 (failed)
function ReviewNotes({ review }: { review: OrderReview }) {
  const { detail } = review;
  const { speech } = speechOf(detail.review_reasons);
  const agent = stoppedAgent(detail.stage);
  const showSpeech = speech !== null && agent !== null && detail.status === 'needs_review';
  return (
    <>
      {showSpeech && <ReviewSpeech agent={agent} speech={speech} />}
      {review.failureReason && <p className="order-review-failure">{review.failureReason}</p>}
    </>
  );
}

interface ReviewViewProps extends Loaded {
  catalog: { customers: readonly CustomerRef[]; products: readonly Product[] };
  canOperate: boolean;
  busy: boolean;
  onDraft: (draft: OrderDraft) => void;
  onApprove: () => void;
  onReject: (reason: string) => void;
  onRetry: () => void;
}

function ReviewView({
  review,
  draft,
  original,
  catalog,
  canOperate,
  busy,
  onDraft,
  onApprove,
  onReject,
  onRetry,
}: ReviewViewProps) {
  const { detail } = review;
  const editable = canOperate && editableStatuses.has(detail.status);
  const { rest } = speechOf(detail.review_reasons);
  const issueLines = detail.lines
    .filter((line) => lineIssue(line, detail.status) !== null)
    .map((line) => line.line_no);

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    onApprove();
  }

  function changeLine(line: LineDraft) {
    onDraft({ ...draft, lines: draft.lines.map((l) => (l.lineNo === line.lineNo ? line : l)) });
  }

  return (
    <div className="order-review-layout">
      <OriginalViewer receiptNo={detail.receipt_no} pages={detail.pages} issueLines={issueLines} />
      <form className="order-review-main" onSubmit={handleSubmit}>
        <h2 className="order-review-title">注文 #{detail.receipt_no}</h2>
        <StageProgress stage={detail.stage} status={detail.status} />
        <ReviewNotes review={review} />
        <HeaderFields
          review={review}
          draft={draft.header}
          customers={catalog.customers}
          editable={editable}
          onChange={(header) => onDraft({ ...draft, header })}
        />
        <LinesTable
          review={review}
          drafts={draft.lines}
          products={catalog.products}
          editable={editable}
          otherReasons={rest}
          onChange={changeLine}
        />
        <ReplyDraft review={review} />
        {hasActions(detail.status, canOperate) && (
          <ReviewActions
            approval={approvalButton(detail.status, changesOf(original, draft, detail))}
            blocked={blankFieldsMessage(original, draft)}
            canReject={editable || detail.status === 'failed'}
            canRetry={detail.status === 'failed'}
            busy={busy}
            onReject={onReject}
            onRetry={onRetry}
          />
        )}
      </form>
    </div>
  );
}

/**
 * 注文の確認。左に原本、右に段階の進み具合・係のせりふ・注文の項目・明細・回答の下書き・操作。
 * 承認・差し戻しには画面に表示していた版番号を付け、断られたら理由を知らせて最新の内容を読み直す。
 * 値のあった項目 (回答納期のほか) を空にしたら、承認を止めて入力を求める。
 */
export function OrderReviewPage() {
  const { id = '' } = useParams();
  const dataSource = useDataSource();
  const canOperate = dataSource.getCurrentUser().role !== 'viewer';
  const { load, setLoad, catalog, reload } = useOrderReview(dataSource, id);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');

  async function run(action: (state: Loaded) => Promise<string>) {
    if (load.kind !== 'ready') return;
    setBusy(true);
    try {
      setMessage(await action(load));
    } catch (error) {
      setMessage(failureMessage(error));
    } finally {
      setBusy(false);
      reload();
    }
  }

  const approve = () =>
    run(async ({ review, original, draft }) => {
      const result = await dataSource.approveOrder(id, {
        version: review.detail.version,
        ...editsOf(original, draft),
      });
      return outcomeMessages[result.outcome];
    });

  const reject = (reason: string) =>
    run(async ({ review }) => {
      await dataSource.rejectOrder(id, { reason, version: review.detail.version });
      return '差し戻しました';
    });

  const retry = () =>
    run(async () => {
      await dataSource.retryOrder(id);
      return '再実行しました';
    });

  return (
    <div className="order-review">
      <p className="order-review-message" role="status">
        {message}
      </p>
      {load.kind === 'loading' && <p>読み込んでいます</p>}
      {load.kind === 'missing' && <p className="order-review-missing">注文が見つかりません</p>}
      {load.kind === 'ready' && (
        <ReviewView
          {...load}
          catalog={catalog}
          canOperate={canOperate}
          busy={busy}
          onDraft={(draft) => setLoad({ ...load, draft })}
          onApprove={() => void approve()}
          onReject={(reason) => void reject(reason)}
          onRetry={() => void retry()}
        />
      )}
    </div>
  );
}
