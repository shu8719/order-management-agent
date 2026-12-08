import {
  batchSummaryText,
  createBatch,
  summarizeBatch,
  type BatchItem,
  type BatchItemStatus,
} from './upload-batch';

function pdf(name: string, size = 100) {
  return new File([new Uint8Array(size)], name, { type: 'application/pdf' });
}

function item(id: number, status: BatchItemStatus): BatchItem {
  return { id, file: pdf(`${id}.pdf`), status };
}

describe('createBatch', () => {
  it('選んだ順に id を振り、送れるものは waiting、だめなものは理由つきで rejected にする', () => {
    const items = createBatch([
      pdf('a.pdf'),
      new File(['x'], 'b.docx', { type: 'application/msword' }),
      pdf('c.pdf', 0),
    ]);
    expect(items.map((i) => [i.id, i.file.name, i.status])).toEqual([
      [0, 'a.pdf', { kind: 'waiting' }],
      [1, 'b.docx', { kind: 'rejected', code: 'unsupported_type' }],
      [2, 'c.pdf', { kind: 'rejected', code: 'empty' }],
    ]);
  });
});

describe('summarizeBatch', () => {
  it('受付・重複・送れず (rejected/forbidden/failed)・未送信 (waiting/sending/notSent) を数える', () => {
    const items = [
      item(0, { kind: 'received', receiptNo: 1 }),
      item(1, { kind: 'received', receiptNo: 2 }),
      item(2, { kind: 'duplicate', receiptNo: 1, orderId: 'o1' }),
      item(3, { kind: 'rejected', code: 'too_large' }),
      item(4, { kind: 'forbidden' }),
      item(5, { kind: 'failed' }),
      item(6, { kind: 'notSent' }),
      item(7, { kind: 'waiting' }),
    ];
    expect(summarizeBatch(items)).toEqual({
      total: 8,
      received: 2,
      duplicate: 1,
      failed: 3,
      notSent: 2,
    });
  });
});

describe('batchSummaryText', () => {
  it('未送信が 0 なら末尾を付けない', () => {
    expect(batchSummaryText({ total: 10, received: 8, duplicate: 1, failed: 1, notSent: 0 })).toBe(
      '10件中 8件受付、1件重複、1件送れず',
    );
  });

  it('未送信があれば末尾に付ける', () => {
    expect(batchSummaryText({ total: 5, received: 2, duplicate: 0, failed: 1, notSent: 2 })).toBe(
      '5件中 2件受付、0件重複、1件送れず、2件未送信',
    );
  });
});
