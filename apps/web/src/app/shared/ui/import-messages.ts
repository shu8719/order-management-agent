import {
  ForbiddenError,
  ImportConflictError,
  ImportRejectedError,
  InvalidRowsError,
  type ImportRejectCode,
} from '../data/data-source';
import { forbiddenMessage } from './forbidden-message';

// 在庫の取り込みを断られた理由の文 (ui-spec 3.8 の表)

const rejectMessages: Record<ImportRejectCode, string> = {
  unsupported_type:
    'この形式のファイルは取り込めません。CSV か Excel（.xlsx）で保存し直してください（古い .xls は使えません）',
  too_large: 'ファイルが大きすぎます（5MB まで）',
  too_many_rows: '行が多すぎます（20,000 行まで）。在庫表を分けてください',
  no_header:
    '見出しの行が見つかりません。品番と在庫数の列の見出しを確かめるか、設定で列の対応を決めてください',
  empty: '取り込める行がありません。ファイルが空でないか確かめてください',
};

const conflictMessages: Record<ImportConflictError['code'], string> = {
  version_conflict:
    'ほかの人が先にこの取り込みを変えました。閉じて、もう一度ファイルを選んでください',
  invalid_state:
    'この取り込みは、すでに反映されたか取り消されています。または、選んだ CSV 出力がすでに反映済みです。閉じて、もう一度ファイルを選んでください',
};

// 上のどれでもない失敗 (5xx・通信の失敗・知らない理由の 400)。アップロード・反映・取り消しのどれにも合う文
const genericMessage = '取り込めませんでした。時間をおいてもう一度試してください';

const invalidRowsMessage =
  '反映できない行があります。新しい在庫数は 0 以上の整数にし、品番がマスタにあることを確かめてください';

// 表に無い理由 (契約より新しいサーバーの理由) は汎用の文
function messageFor(table: Record<string, string>, code: string): string {
  return table[code] ?? genericMessage;
}

/**
 * 在庫の取り込みが失敗したときの文。ファイルを断る理由 (400)・409・行の誤り (422)・役割が
 * 足りない (403) ならその文、ほかの失敗 (5xx・通信の失敗・知らない理由) は汎用の文を返す
 */
export function importErrorMessageOf(error: unknown): string {
  if (error instanceof ImportRejectedError) return messageFor(rejectMessages, error.code);
  if (error instanceof ImportConflictError) return messageFor(conflictMessages, error.code);
  if (error instanceof InvalidRowsError) return invalidRowsMessage;
  if (error instanceof ForbiddenError) return forbiddenMessage;
  return genericMessage;
}
