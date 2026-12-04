import { addTransitionType, startTransition, useEffect, useState } from 'react';
import { useSearchParams } from 'react-router';
import { useDataSource } from '../shared/data/data-source-context';
import {
  ForbiddenError,
  NothingToExportError,
  type ExportRecord,
  type ExportStatus,
  type OrderListPage,
  type OrderListQuery,
} from '../shared/data/data-source';
import { useOrderSummaries } from '../shared/data/use-subscriptions';
import { exportFileName } from '../shared/time/tokyo-time';
import { forbiddenMessage } from '../shared/ui/forbidden-message';
import { ExportPanel } from './ExportPanel';
import { OrderFilters } from './OrderFilters';
import { parseOrderListQuery, toSearchParams } from './order-list-query';
import { orderListTransition, OrdersTable } from './OrdersTable';
import './OrdersPage.css';
import { Pagination } from './Pagination';

// ダウンロードした CSV をブラウザに保存させる
function saveFile(blob: Blob, fileName: string) {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = fileName;
  link.click();
  URL.revokeObjectURL(url);
}

function OrdersResult({ page, query }: { page: OrderListPage | null; query: OrderListQuery }) {
  if (page === null) return <p className="orders-page-empty">読み込んでいます</p>;
  if (page.items.length === 0) {
    const text = page.counts.all === 0 ? '注文はまだありません' : '条件に合う注文はありません';
    return <p className="orders-page-empty">{text}</p>;
  }
  return (
    <>
      <OrdersTable orders={page.items} />
      <Pagination query={query} total={page.total} pageSize={page.pageSize} />
    </>
  );
}

// 一覧を取り直す。注文の要約 (summaries) の変化を合図にする
function useOrderList(queryKey: string, summaries: unknown): OrderListPage | null {
  const dataSource = useDataSource();
  const [page, setPage] = useState<OrderListPage | null>(null);
  useEffect(() => {
    let active = true;
    void dataSource
      .listOrders(parseOrderListQuery(new URLSearchParams(queryKey)))
      .then((result) => {
        // 並びの変化を View Transitions でつなぐため、結果の反映を種類付きの transition にする
        // (URL を変えただけの遷移では行を動かさない。OrdersTable の rowTransition)
        if (!active) return;
        startTransition(() => {
          addTransitionType(orderListTransition);
          setPage(result);
        });
      });
    return () => {
      active = false;
    };
  }, [dataSource, queryKey, summaries]);
  return page;
}

// 画面に戻ってきた (window の focus) 回数。ほかの担当者の CSV 出力は注文の要約を変えないので、
// 戻ってきたときに出力の状況を読み直す合図にする
function useFocusCount(): number {
  const [count, setCount] = useState(0);
  useEffect(() => {
    const onFocus = () => setCount((n) => n + 1);
    window.addEventListener('focus', onFocus);
    return () => window.removeEventListener('focus', onFocus);
  }, []);
  return count;
}

function useExportStatus(enabled: boolean, summaries: unknown) {
  const dataSource = useDataSource();
  const focused = useFocusCount();
  const [status, setStatus] = useState<ExportStatus | null>(null);
  useEffect(() => {
    if (!enabled) return;
    let active = true;
    void dataSource.getExportStatus().then((next) => {
      if (active) setStatus(next);
    });
    return () => {
      active = false;
    };
  }, [enabled, dataSource, summaries, focused]);
  return [status, setStatus] as const;
}

/** CSV を作れなかったときの文 (断られた理由が分からないとき。ui-spec 2 章) */
const exportFailedMessage = 'CSVを作れませんでした。しばらくしてからもう一度お試しください';

/** CSV をダウンロードできなかったときの文 (ui-spec 2 章) */
const downloadFailedMessage =
  'CSVをダウンロードできませんでした。しばらくしてからもう一度お試しください';

// CSV のダウンロードに失敗したときの文
function downloadErrorMessage(error: unknown): string {
  if (error instanceof ForbiddenError) return forbiddenMessage;
  console.error(error);
  return downloadFailedMessage;
}

// CSV の出力を断られたときの文
function exportErrorMessage(error: unknown): string {
  if (error instanceof NothingToExportError) return '出力する確定の注文はありません';
  if (error instanceof ForbiddenError) return forbiddenMessage;
  console.error(error);
  return exportFailedMessage;
}

/**
 * 注文一覧。絞り込み・検索・期間・並び順・ページは URL の検索パラメータに持つ。
 * 注文の要約の購読を変更の合図にして、一覧を取り直す (本物版では Firestore の変更を合図に API を呼ぶ)。
 */
export function OrdersPage() {
  const dataSource = useDataSource();
  const canExport = dataSource.getCurrentUser().role !== 'viewer';
  const [params, setParams] = useSearchParams();
  const query = parseOrderListQuery(params);
  const summaries = useOrderSummaries();
  const page = useOrderList(toSearchParams(query).toString(), summaries);
  const [exportStatus, setExportStatus] = useExportStatus(canExport, summaries);
  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState('');

  async function handleExport() {
    setExporting(true);
    setExportError('');
    try {
      try {
        await dataSource.createExport();
      } catch (error) {
        setExportError(exportErrorMessage(error));
      }
      // 断られたときも、件数が古かったかもしれないので読み直す。読み直せなければ前の件数のまま
      // (画面に戻ってきたときに、また読み直す)
      try {
        setExportStatus(await dataSource.getExportStatus());
      } catch (error) {
        console.error(error);
      }
    } finally {
      setExporting(false);
    }
  }

  // 失敗したら、処理しない拒否にせず、出力の失敗と同じ場所に文を出す
  async function handleDownload(record: ExportRecord) {
    setExportError('');
    try {
      saveFile(await dataSource.downloadExport(record.id), exportFileName(record.created_at));
    } catch (error) {
      setExportError(downloadErrorMessage(error));
    }
  }

  return (
    <div className="orders-page">
      <div className="orders-page-layout">
        <div className="orders-page-main">
          <OrderFilters
            query={query}
            counts={page?.counts ?? null}
            onChange={(next) => setParams(toSearchParams(next))}
          />
          <OrdersResult page={page} query={query} />
        </div>
        {canExport && (
          <ExportPanel
            status={exportStatus}
            exporting={exporting}
            error={exportError}
            onExport={() => void handleExport()}
            onDownload={(record) => void handleDownload(record)}
          />
        )}
      </div>
    </div>
  );
}
