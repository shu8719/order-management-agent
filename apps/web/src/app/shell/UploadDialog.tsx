import { useId, useRef, type Ref, type SubmitEvent } from 'react';
import { useDataSource } from '../shared/data/data-source-context';
import { uploadAccept } from '../shared/domain/upload';
import { maxBatchFiles } from '../shared/domain/upload-batch';
import { UploadBatchList } from './UploadBatchList';
import { UploadDropZone } from './UploadDropZone';
import { useUploadBatch, type SelectionError } from './useUploadBatch';
import './UploadDialog.css';

interface UploadDialogProps {
  ref: Ref<HTMLDialogElement>;
  /** 閉じる (ボタン、既存の注文へのリンク)。親が close() を呼ぶ */
  onClose: () => void;
}

function selectionErrorMessage(error: SelectionError): string {
  return error.kind === 'missing'
    ? 'ファイルを選んでください'
    : `一度に送れるのは ${maxBatchFiles} 件までです（${error.count} 件選ばれています）`;
}

/** 送信中は開発側だけが閉じられる (Esc・戻るで閉じない)。closedby 未対応のブラウザは onCancel で止める */
function closedByWhile(sending: boolean) {
  return sending ? 'none' : 'closerequest';
}

/**
 * 注文書のアップロード (モーダルの <dialog>)。複数のファイルを選び、選んだ順に 1 枚ずつ送る。
 * 種類と 20MB は送る前に確かめる (使い勝手のためで、正本はサーバー)。結果は行ごとに出し、
 * 送り終えたらまとめだけを読み上げる。送信中は閉じさせず、「中止」で残りを止める。
 */
export function UploadDialog({ ref, onClose }: UploadDialogProps) {
  const dataSource = useDataSource();
  const titleId = useId();
  const inputId = useId();
  const errorId = useId();
  const batch = useUploadBatch((file) => dataSource.uploadDocument(file));
  const { selectionError } = batch;
  const inputRef = useRef<HTMLInputElement>(null);

  // 入力欄を空にする。同じファイルを選び直したときにも change が起き、送り直せるように
  function clearInput() {
    if (inputRef.current) inputRef.current.value = '';
  }

  function handleSubmit(event: SubmitEvent<HTMLFormElement>) {
    event.preventDefault();
    void batch.submit().then(clearInput);
  }

  function handleClose() {
    batch.reset();
    clearInput();
  }

  function handleDroppedFiles(files: FileList) {
    batch.select(files);
    clearInput();
  }

  return (
    <dialog
      ref={ref}
      className="modal-dialog"
      aria-labelledby={titleId}
      closedby={closedByWhile(batch.sending)}
      onCancel={(event) => {
        // 送信中は Esc で閉じさせない (止めるときは「中止」)
        if (batch.sending) event.preventDefault();
      }}
      onClose={handleClose}
    >
      <form className="modal-dialog-body" onSubmit={handleSubmit}>
        <h2 id={titleId} className="modal-dialog-title">
          注文書をアップロード
        </h2>
        <p className="upload-dialog-note">
          PDF・PNG・JPEG・TIFF、1 ファイル 20MB・30 ページまで、一度に {maxBatchFiles} 件まで
        </p>
        <UploadDropZone disabled={batch.sending} onFiles={handleDroppedFiles}>
          <label htmlFor={inputId}>注文書のファイル</label>
          <input
            ref={inputRef}
            id={inputId}
            type="file"
            multiple
            accept={uploadAccept}
            disabled={batch.sending}
            aria-invalid={selectionError !== null}
            aria-describedby={selectionError ? errorId : undefined}
            onChange={(event) => batch.select(event.currentTarget.files)}
          />
        </UploadDropZone>
        <UploadBatchList items={batch.items} linksEnabled={!batch.sending} onNavigate={onClose} />
        <div aria-live="polite">
          {selectionError && (
            <p id={errorId} className="upload-dialog-error">
              {selectionErrorMessage(selectionError)}
            </p>
          )}
          {batch.summary && <p className="upload-dialog-message">{batch.summary}</p>}
        </div>
        <div className="modal-dialog-actions">
          {batch.sending && (
            <button type="button" className="button button-secondary" onClick={batch.stop}>
              中止
            </button>
          )}
          <button
            type="button"
            className="button button-secondary"
            disabled={batch.sending}
            onClick={onClose}
          >
            閉じる
          </button>
          <button type="submit" className="button button-primary" disabled={batch.sending}>
            送信
          </button>
        </div>
      </form>
    </dialog>
  );
}
