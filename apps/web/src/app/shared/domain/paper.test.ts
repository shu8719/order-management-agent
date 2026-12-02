import { orderSummary } from '../../../test/order-summary';
import { deskRoute, paperDesk } from './paper';

describe('paperDesk (紙を置く机)', () => {
  it.each([
    ['intake', 'queued', 'intake'],
    ['extraction', 'processing', 'extraction'],
    ['matching', 'needs_review', 'matching'],
    ['allocation', 'processing', 'allocation'],
    ['reply', 'processing', 'reply'],
    ['done', 'awaiting_approval', 'manager'],
  ] as const)('stage=%s・status=%s の紙は %s の机に置く', (stage, status, desk) => {
    expect(paperDesk(orderSummary({ id: 'a', stage, status }))).toBe(desk);
  });

  it.each(['confirmed', 'rejected', 'failed'] as const)('%s の注文の紙は置かない', (status) => {
    expect(paperDesk(orderSummary({ id: 'a', stage: 'done', status }))).toBeNull();
  });
});

describe('deskRoute (段階を飛んだときに紙が経由する机)', () => {
  it('隣の机へ移るときは経由しない', () => {
    expect(deskRoute('extraction', 'matching')).toEqual([]);
  });

  it('段階を飛ぶと、飛ばした机を順に経由する', () => {
    expect(deskRoute('extraction', 'reply')).toEqual(['matching', 'allocation']);
    expect(deskRoute('allocation', 'manager')).toEqual(['reply']);
  });

  it('前の段階へ戻るとき (修正のやり直し) は経由しない', () => {
    expect(deskRoute('reply', 'allocation')).toEqual([]);
  });
});
