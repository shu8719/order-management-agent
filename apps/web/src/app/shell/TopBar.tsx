import { Search, Upload } from 'lucide-react';
import { useId, type SubmitEvent } from 'react';
import { formatTokyoDateTime } from '../shared/time/tokyo-time';
import './TopBar.css';

interface TopBarProps {
  title: string;
  tenantName: string;
  /** 最終更新時刻 (ISO 8601)。読み込み中や注文がなければ null で、見えない場所取りを置く */
  lastUpdated: string | null;
  /** 「注文書をアップロード」を押したとき。null ならボタンを出さない (viewer) */
  onUpload: (() => void) | null;
}

// 上部の検索欄の中身は、注文一覧の検索 (ステップ 3) とは別に、後のステップで作る
function preventSubmit(event: SubmitEvent<HTMLFormElement>) {
  event.preventDefault();
}

export function TopBar({ title, tenantName, lastUpdated, onUpload }: TopBarProps) {
  const searchId = useId();
  return (
    <header className="top-bar">
      <div className="top-bar-heading">
        <h1 className="top-bar-title">{title}</h1>
        <p className="top-bar-meta">
          <span>{tenantName}</span>
          {lastUpdated !== null ? (
            <span>
              最終更新 <time dateTime={lastUpdated}>{formatTokyoDateTime(lastUpdated)}</time>
            </span>
          ) : (
            // 読み込み中は、同じ幅の見えない場所取りを置く (後から時刻が出て見出しが広がり、検索とボタンが折り返して画面が動くのを防ぐ)
            <span className="top-bar-meta-placeholder" aria-hidden="true">
              最終更新 00/00 00:00
            </span>
          )}
        </p>
      </div>
      <search className="top-bar-search">
        <form onSubmit={preventSubmit}>
          <label className="visually-hidden" htmlFor={searchId}>
            注文番号・取引先で検索
          </label>
          <Search className="top-bar-search-icon" />
          <input
            id={searchId}
            className="input top-bar-search-input"
            type="search"
            name="q"
            placeholder="注文番号・取引先で検索"
          />
        </form>
      </search>
      {onUpload && (
        <button type="button" className="button button-primary" onClick={onUpload}>
          <Upload className="button-icon" />
          注文書をアップロード
        </button>
      )}
    </header>
  );
}
