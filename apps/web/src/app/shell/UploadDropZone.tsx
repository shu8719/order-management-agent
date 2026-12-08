import { useState, type DragEvent, type ReactNode } from 'react';

interface UploadDropZoneProps {
  /** 送信中など、ドロップを受けないとき */
  disabled: boolean;
  onFiles: (files: FileList) => void;
  children: ReactNode;
}

/**
 * ファイル選択の欄を囲み、ファイルのドロップも受ける領域。キーボードでは中の
 * <input type="file"> で選ぶ (ドロップはマウス・タッチの近道)。
 */
export function UploadDropZone({ disabled, onFiles, children }: UploadDropZoneProps) {
  const [dragging, setDragging] = useState(false);

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    // 既定の動き (ファイルをページとして開き、アプリを離れる) は送信中も止める
    event.preventDefault();
    if (disabled) {
      event.dataTransfer.dropEffect = 'none';
      return;
    }
    setDragging(true);
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    setDragging(false);
    if (!disabled) onFiles(event.dataTransfer.files);
  }

  return (
    // eslint-disable-next-line jsx-a11y/no-noninteractive-element-interactions -- ドロップはマウス・タッチの近道。キーボードでは中の <input type="file"> で選べる
    <div
      role="group"
      aria-label="注文書のファイル（ドロップでも追加できます）"
      className="upload-drop-zone"
      data-dragging={dragging || undefined}
      onDragOver={handleDragOver}
      onDragLeave={() => setDragging(false)}
      onDrop={handleDrop}
    >
      {children}
      <p className="upload-drop-zone-hint">ここにファイルをドロップしても選べます</p>
    </div>
  );
}
