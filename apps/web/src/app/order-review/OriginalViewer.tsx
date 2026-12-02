import { useId, useRef, useState, type Ref } from 'react';
import type { OrderDetail } from '../shared/data/data-source';
import './OriginalViewer.css';

type Page = OrderDetail['pages'][number];

interface OriginalViewerProps {
  receiptNo: number;
  pages: OrderDetail['pages'];
  /** 確認が必要な明細の行番号 (原本の上の位置が分からないので、行番号で対応させる) */
  issueLines: readonly number[];
}

function IssueMarker({ issueLines }: { issueLines: readonly number[] }) {
  if (issueLines.length === 0) return null;
  return (
    <p className="original-viewer-issues">
      確認が必要な行: {issueLines.map((n) => `${n}行目`).join('・')}
    </p>
  );
}

interface PageBarProps {
  index: number;
  count: number;
  onPage: (index: number) => void;
  onZoom: () => void;
}

function PageBar({ index, count, onPage, onZoom }: PageBarProps) {
  return (
    <div className="original-viewer-bar">
      <button
        type="button"
        className="button button-secondary"
        disabled={index === 0}
        onClick={() => onPage(index - 1)}
      >
        前のページ
      </button>
      <span className="original-viewer-count">
        {Math.min(index + 1, count)} / {count} ページ
      </span>
      <button
        type="button"
        className="button button-secondary"
        disabled={index >= count - 1}
        onClick={() => onPage(index + 1)}
      >
        次のページ
      </button>
      <button
        type="button"
        className="button button-secondary"
        disabled={count === 0}
        onClick={onZoom}
      >
        拡大
      </button>
    </div>
  );
}

// 原本の拡大 (モーダルの <dialog>)
function ZoomDialog({
  ref,
  page,
  title,
  onClose,
}: {
  ref: Ref<HTMLDialogElement>;
  page: Page | undefined;
  title: string;
  onClose: () => void;
}) {
  const titleId = useId();
  return (
    <dialog ref={ref} className="modal-dialog original-viewer-dialog" aria-labelledby={titleId}>
      <div className="modal-dialog-body">
        <h3 id={titleId} className="modal-dialog-title">
          {title}
        </h3>
        <div className="original-viewer-zoom">
          {page && <img src={page.url} alt="" width={1200} height={1696} />}
        </div>
        <div className="modal-dialog-actions">
          <button type="button" className="button button-secondary" onClick={onClose}>
            閉じる
          </button>
        </div>
      </div>
    </dialog>
  );
}

function altOf(receiptNo: number, page: Page | undefined): string {
  return page ? `#${receiptNo} の原本 ${page.page_no}ページ目` : '';
}

/** 原本 (ページ画像・ページ送り・拡大)。確認が必要な箇所は、黄色の印と行番号で示す。 */
export function OriginalViewer({ receiptNo, pages, issueLines }: OriginalViewerProps) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [index, setIndex] = useState(0);
  const page = pages[index];
  const alt = altOf(receiptNo, page);
  return (
    <section className="original-viewer" aria-labelledby={titleId}>
      <h3 id={titleId} className="visually-hidden">
        原本
      </h3>
      <IssueMarker issueLines={issueLines} />
      {page ? (
        <img className="original-viewer-page" src={page.url} alt={alt} width={600} height={848} />
      ) : (
        <p>原本の画像がありません</p>
      )}
      <PageBar
        index={index}
        count={pages.length}
        onPage={setIndex}
        onZoom={() => dialogRef.current?.showModal()}
      />
      <ZoomDialog
        ref={dialogRef}
        page={page}
        title={alt}
        onClose={() => dialogRef.current?.close()}
      />
    </section>
  );
}
