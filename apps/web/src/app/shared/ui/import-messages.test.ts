import {
  ForbiddenError,
  ImportConflictError,
  ImportRejectedError,
  InvalidRowsError,
  type ImportRejectCode,
} from '../data/data-source';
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
      'この取り込みは、すでに反映されたか取り消されています。閉じて、もう一度ファイルを選んでください',
    );
  });

  it('行の誤り (422) は、直し方を伝える', () => {
    expect(importErrorMessageOf(new InvalidRowsError([]))).toBe(
      '反映できない行があります。新しい在庫数は 0 以上の整数にし、品番がマスタにあることを確かめてください',
    );
  });

  it('役割が足りないときは権限の文、ほかの失敗は投げ直す', () => {
    expect(importErrorMessageOf(new ForbiddenError())).toBe('この操作の権限がありません');
    expect(() => importErrorMessageOf(new Error('boom'))).toThrow('boom');
  });
});
