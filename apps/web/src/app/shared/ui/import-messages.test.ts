import {
  ForbiddenError,
  ImportConflictError,
  ImportRejectedError,
  InvalidRowsError,
  type ImportRejectCode,
} from '../data/data-source';
import { ApiError } from '../live/api-client';
import { importErrorMessageOf } from './import-messages';

describe('在庫の取り込みを断られたときの文', () => {
  const rejected: readonly [ImportRejectCode, string][] = [
    [
      'unsupported_type',
      'この形式のファイルは取り込めません。CSV か Excel（.xlsx）で保存し直してください（古い .xls は使えません）',
    ],
    ['too_large', 'ファイルが大きすぎます（5MB まで）'],
    ['too_many_rows', '行が多すぎます（20,000 行まで）。在庫表を分けてください'],
    [
      'no_header',
      '見出しの行が見つかりません。品番と在庫数の列の見出しを確かめるか、設定で列の対応を決めてください',
    ],
    ['empty', '取り込める行がありません。ファイルが空でないか確かめてください'],
  ];

  it.each(rejected)('ファイルを断る理由 %s は、決まった文にする', (code, message) => {
    expect(importErrorMessageOf(new ImportRejectedError(code))).toBe(message);
  });

  it('409 の version_conflict と invalid_state は、別の文にする', () => {
    expect(importErrorMessageOf(new ImportConflictError('version_conflict'))).toBe(
      'ほかの人が先にこの取り込みを変えました。閉じて、もう一度ファイルを選んでください',
    );
    expect(importErrorMessageOf(new ImportConflictError('invalid_state'))).toBe(
      'この取り込みは、すでに反映されたか取り消されています。または、選んだ CSV 出力がすでに反映済みです。閉じて、もう一度ファイルを選んでください',
    );
  });

  it('行の誤り (422) は、直し方を伝える', () => {
    expect(importErrorMessageOf(new InvalidRowsError([]))).toBe(
      '反映できない行があります。新しい在庫数は 0 以上の整数にし、品番がマスタにあることを確かめてください',
    );
  });

  it('役割が足りないときは権限の文', () => {
    expect(importErrorMessageOf(new ForbiddenError())).toBe('この操作の権限がありません');
  });

  it('ほかの失敗 (5xx・通信の失敗・知らない理由) は、投げ直さず汎用の文にする', () => {
    const generic = '取り込めませんでした。時間をおいてもう一度試してください';
    expect(importErrorMessageOf(new Error('boom'))).toBe(generic);
    expect(importErrorMessageOf(new ApiError(503, null))).toBe(generic);
    expect(importErrorMessageOf(new TypeError('Failed to fetch'))).toBe(generic);
    expect(importErrorMessageOf(new ImportRejectedError('nope' as ImportRejectCode))).toBe(generic);
  });
});
