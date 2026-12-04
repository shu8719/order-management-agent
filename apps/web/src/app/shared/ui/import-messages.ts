import {
  ImportConflictError,
  ImportRejectedError,
  InvalidRowsError,
  type ImportRejectCode,
} from '../data/data-source';
import { forbiddenMessageOf } from './forbidden-message';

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
    'この取り込みは、すでに反映されたか取り消されています。閉じて、もう一度ファイルを選んでください',
};

const invalidRowsMessage =
  '反映できない行があります。新しい在庫数は 0 以上の整数にし、品番がマスタにあることを確かめてください';

/**
 * 在庫の取り込みを断られたときの文。ファイルを断る理由 (400)・409・行の誤り (422)・
 * 役割が足りない (403) なら、その文を返す。ほかの失敗は投げ直す
 */
export function importErrorMessageOf(error: unknown): string {
  if (error instanceof ImportRejectedError) return rejectMessages[error.code];
  if (error instanceof ImportConflictError) return conflictMessages[error.code];
  if (error instanceof InvalidRowsError) return invalidRowsMessage;
  return forbiddenMessageOf(error);
}
