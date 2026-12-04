import {
  approvalButton,
  blankFieldsMessage,
  changesOf,
  editsOf,
  rejectReasonError,
  restartStageOf,
  type OrderDraft,
  type OrderPosition,
} from './order-edit';

const original: OrderDraft = {
  header: { customerId: 'c1', orderNumber: 'PO-1042', requestedDate: '2026-12-10' },
  lines: [
    {
      lineNo: 1,
      productId: 'p1',
      productCode: 'HB-M8-30',
      productLocked: false,
      quantity: 200,
      unit: '本',
      rawName: '六角ボルト M8×30',
      replyDate: null,
    },
    {
      lineNo: 2,
      productId: 'p2',
      productCode: 'HN-M8',
      productLocked: false,
      quantity: 200,
      unit: '個',
      rawName: '六角ナット M8',
      replyDate: null,
    },
  ],
};

function editLine(lineNo: number, patch: Partial<OrderDraft['lines'][number]>): OrderDraft {
  return {
    ...original,
    lines: original.lines.map((line) => (line.lineNo === lineNo ? { ...line, ...patch } : line)),
  };
}

function editHeader(patch: Partial<OrderDraft['header']>): OrderDraft {
  return { ...original, header: { ...original.header, ...patch } };
}

const atMatching: OrderPosition = { status: 'needs_review', stage: 'matching' };
const awaiting: OrderPosition = { status: 'awaiting_approval', stage: 'done' };

describe('changesOf (直した項目)', () => {
  it('何も直していなければ、変更なし', () => {
    expect(changesOf(original, original, awaiting)).toEqual({
      changed: false,
      calc: false,
      changedLines: [],
      restart: null,
    });
  });

  it.each([
    ['数量', editLine(1, { quantity: 300 })],
    ['品番', editLine(1, { productId: 'p9', productCode: 'X-9' })],
    ['単位', editLine(2, { unit: '箱' })],
    ['希望納期', editHeader({ requestedDate: '2026-12-20' })],
    ['取引先', editHeader({ customerId: 'c2' })],
  ])('%s は計算に関わる項目', (_name, draft) => {
    expect(changesOf(original, draft, awaiting)).toMatchObject({ changed: true, calc: true });
  });

  it('品名の表記は計算に関わらない項目', () => {
    expect(
      changesOf(original, editLine(2, { rawName: '六角ナット M8 (黒)' }), awaiting),
    ).toMatchObject({ changed: true, calc: false, restart: null });
  });

  describe('回答の文面に出る項目 (回答納期・注文番号)', () => {
    const replyEdits = [
      ['回答納期', editLine(2, { replyDate: '2026-12-15' })],
      ['回答納期を消す', { ...editLine(2, { replyDate: null }) }],
      ['注文番号', editHeader({ orderNumber: 'PO-1042-2' })],
    ] as const;
    const withReplyDate = editLine(2, { replyDate: '2026-12-10' });

    it.each(replyEdits)(
      'awaiting_approval で %s を直すと、回答係から作り直す計算に関わる修正',
      (_name, draft) => {
        const before = draft.lines[1]?.replyDate === null ? withReplyDate : original;
        const changes = changesOf(before, draft, awaiting);
        expect(changes).toMatchObject({ changed: true, calc: true, restart: 'reply' });
        expect(approvalButton('awaiting_approval', changes)).toEqual({
          kind: 'recompute',
          label: '修正して再計算',
        });
        expect(restartStageOf(changes)).toBe('reply');
      },
    );

    it.each(['allocation', 'reply'] as const)(
      'needs_review (%s) では「承認して再開」のまま',
      (stage) => {
        const changes = changesOf(original, editLine(2, { replyDate: '2026-12-15' }), {
          status: 'needs_review',
          stage,
        });
        expect(changes).toMatchObject({ changed: true, calc: false });
        expect(approvalButton('needs_review', changes)).toEqual({
          kind: 'resume',
          label: '承認して再開',
        });
      },
    );

    it('数量も直したら、在庫係からやり直す', () => {
      const draft = editLine(2, { replyDate: '2026-12-15', quantity: 1 });
      expect(restartStageOf(changesOf(original, draft, awaiting))).toBe('allocation');
    });
  });

  describe('品番が決まっていなかった行で品番を選ぶ', () => {
    const unmatched: OrderDraft = {
      ...original,
      lines: original.lines.map((l) =>
        l.lineNo === 1 ? { ...l, productId: null, productCode: null } : l,
      ),
    };
    const chosen = editLine(1, { productId: 'p1', productCode: 'HB-M8-30' });

    it('awaiting_approval では計算に関わる修正 (まだ引き当てていないので在庫係から)', () => {
      const changes = changesOf(unmatched, chosen, awaiting);
      expect(changes).toMatchObject({ changed: true, calc: true, changedLines: [1] });
      expect(approvalButton('awaiting_approval', changes)).toEqual({
        kind: 'recompute',
        label: '修正して再計算',
      });
      expect(restartStageOf(changes)).toBe('allocation');
    });

    it.each(['allocation', 'reply'] as const)(
      'needs_review で %s に止まっていれば計算に関わる修正 (次の段階ではなく在庫係から)',
      (stage) => {
        const changes = changesOf(unmatched, chosen, { status: 'needs_review', stage });
        expect(changes).toMatchObject({ changed: true, calc: true, changedLines: [1] });
        expect(approvalButton('needs_review', changes)).toEqual({
          kind: 'recompute',
          label: '修正して再計算',
        });
      },
    );

    it.each(['intake', 'extraction', 'matching'] as const)(
      'needs_review で %s に止まっていれば、どのみち在庫係より前から再開するので「承認して再開」',
      (stage) => {
        const changes = changesOf(unmatched, chosen, { status: 'needs_review', stage });
        expect(changes).toMatchObject({ changed: true, calc: false, changedLines: [1] });
        expect(approvalButton('needs_review', changes)).toEqual({
          kind: 'resume',
          label: '承認して再開',
        });
      },
    );

    it('決まっていた品番を別の品番に変えるのは、照合で止まっていても計算に関わる修正', () => {
      const changes = changesOf(original, editLine(1, { productId: 'p9' }), atMatching);
      expect(changes).toMatchObject({ calc: true });
    });
  });

  it('直した明細の行番号を返す', () => {
    const draft = editLine(2, { rawName: 'x' });
    expect(
      changesOf(
        original,
        {
          ...draft,
          lines: draft.lines.map((l) => (l.lineNo === 1 ? { ...l, rawName: 'y' } : l)),
        },
        awaiting,
      ).changedLines,
    ).toEqual([1, 2]);
  });
});

describe('approvalButton (承認のボタン。docs/prd.md 「注文の確認」の 6 マス)', () => {
  it('needs_review・直していない → 承認して再開', () => {
    expect(approvalButton('needs_review', changesOf(original, original, atMatching))).toEqual({
      kind: 'resume',
      label: '承認して再開',
    });
  });

  it('needs_review・計算に関わらない項目だけ → 承認して再開 (修正を保存して再開)', () => {
    expect(
      approvalButton(
        'needs_review',
        changesOf(original, editLine(2, { rawName: 'x' }), atMatching),
      ),
    ).toEqual({ kind: 'resume', label: '承認して再開' });
  });

  it('needs_review・計算に関わる項目 → 修正して再計算', () => {
    expect(
      approvalButton('needs_review', changesOf(original, editLine(1, { quantity: 1 }), atMatching)),
    ).toEqual({ kind: 'recompute', label: '修正して再計算' });
  });

  it('awaiting_approval・直していない → 承認', () => {
    expect(approvalButton('awaiting_approval', changesOf(original, original, awaiting))).toEqual({
      kind: 'approve',
      label: '承認',
    });
  });

  it('awaiting_approval・計算に関わらない項目だけ → {N}行目を修正して承認', () => {
    expect(
      approvalButton(
        'awaiting_approval',
        changesOf(original, editLine(2, { rawName: 'x' }), awaiting),
      ),
    ).toEqual({ kind: 'approve', label: '2行目を修正して承認' });
  });

  it('awaiting_approval・計算に関わる項目 → 修正して再計算', () => {
    expect(
      approvalButton(
        'awaiting_approval',
        changesOf(original, editHeader({ customerId: 'c2' }), awaiting),
      ),
    ).toEqual({ kind: 'recompute', label: '修正して再計算' });
  });

  it('awaiting_approval・注文番号を直したら、回答の文面を作り直すので修正して再計算', () => {
    expect(
      approvalButton(
        'awaiting_approval',
        changesOf(original, editHeader({ orderNumber: 'x' }), awaiting),
      ),
    ).toEqual({ kind: 'recompute', label: '修正して再計算' });
  });

  it.each(['queued', 'processing', 'confirmed', 'rejected', 'failed'] as const)(
    '%s の注文には承認のボタンを出さない',
    (status) => {
      expect(
        approvalButton(status, changesOf(original, original, { status, stage: 'matching' })),
      ).toBeNull();
    },
  );
});

describe('restartStageOf (やり直す段階)', () => {
  it('取引先を直したら照合係から、ほかの計算に関わる項目なら在庫係から', () => {
    expect(restartStageOf(changesOf(original, editHeader({ customerId: 'c2' }), awaiting))).toBe(
      'matching',
    );
    expect(restartStageOf(changesOf(original, editLine(1, { quantity: 1 }), awaiting))).toBe(
      'allocation',
    );
  });

  it('単位を直したら、品番を人が決めていない明細は照合係から (backend の test_unit_edit_restarts_matching_unless_locked と同じ判定)', () => {
    expect(restartStageOf(changesOf(original, editLine(1, { unit: '箱' }), awaiting))).toBe(
      'matching',
    );
    // 数量も直しても、いちばん前の段階
    expect(
      restartStageOf(changesOf(original, editLine(1, { unit: '箱', quantity: 1 }), awaiting)),
    ).toBe('matching');
  });

  it('単位を直しても、人が選んだ品番の明細は在庫係から', () => {
    const locked = editLine(1, { productLocked: true });
    expect(
      restartStageOf(
        changesOf(
          locked,
          {
            ...locked,
            lines: locked.lines.map((l) => (l.lineNo === 1 ? { ...l, unit: '箱' } : l)),
          },
          awaiting,
        ),
      ),
    ).toBe('allocation');
  });

  it('同じ承認で品番も選んだ明細は、その品番が人の選んだものなので在庫係から', () => {
    const draft = editLine(1, { unit: '箱', productId: 'p9', productCode: 'X-9' });
    expect(restartStageOf(changesOf(original, draft, awaiting))).toBe('allocation');
  });

  it('品番が決まっていない明細の単位も照合係から', () => {
    const undecided = editLine(1, { productId: null, productCode: null });
    const draft = {
      ...undecided,
      lines: undecided.lines.map((l) => (l.lineNo === 1 ? { ...l, unit: '箱' } : l)),
    };
    expect(restartStageOf(changesOf(undecided, draft, awaiting))).toBe('matching');
  });

  it('やり直しの要らない修正なら null', () => {
    expect(restartStageOf(changesOf(original, editLine(1, { rawName: 'x' }), awaiting))).toBeNull();
  });
});

describe('editsOf (承認のリクエストに付ける修正)', () => {
  it('直した行と項目だけを送る', () => {
    const draft = editLine(1, { quantity: 300 });
    expect(editsOf(original, { ...draft, header: { ...draft.header, orderNumber: 'X' } })).toEqual({
      lineEdits: [{ line_no: 1, quantity: 300 }],
      headerEdit: { order_number: 'X' },
    });
  });

  it('品番の変更は product_id で、回答納期は同じ行の reply_date で送る', () => {
    expect(
      editsOf(
        original,
        editLine(2, { productId: 'p9', productCode: 'X', replyDate: '2026-12-15' }),
      ),
    ).toEqual({
      lineEdits: [{ line_no: 2, product_id: 'p9', reply_date: '2026-12-15' }],
      headerEdit: null,
    });
  });

  it('回答納期を消したときは reply_date: null を送る', () => {
    const withReply = editLine(1, { replyDate: '2026-12-15' });
    expect(editsOf(withReply, editLine(1, { replyDate: null }))).toEqual({
      lineEdits: [{ line_no: 1, reply_date: null }],
      headerEdit: null,
    });
  });

  it('回答納期のほかは null を送らない (空にした項目は送らず、承認を止める)', () => {
    const draft = editLine(1, { quantity: null, unit: null, productId: null });
    const edits = editsOf(original, {
      ...draft,
      header: { customerId: null, orderNumber: null, requestedDate: null },
    });
    expect(edits).toEqual({ lineEdits: [], headerEdit: null });
  });
});

describe('blankFieldsMessage (空にした項目があると承認できない)', () => {
  it('何も空にしていなければ null', () => {
    expect(blankFieldsMessage(original, editLine(1, { quantity: 300 }))).toBeNull();
  });

  it('元は値があった項目を空にしたら、場所と項目を挙げて入力を求める', () => {
    const draft = editLine(2, { quantity: null, rawName: '' });
    expect(
      blankFieldsMessage(original, { ...draft, header: { ...draft.header, orderNumber: null } }),
    ).toBe('注文番号、2行目の数量、2行目の品名を入力してください');
  });

  it.each([
    ['取引先', editHeader({ customerId: null })],
    ['希望納期', editHeader({ requestedDate: null })],
    ['1行目の品番', editLine(1, { productId: null, productCode: 'X-UNKNOWN' })],
    ['1行目の単位', editLine(1, { unit: null })],
  ])('%s を空にしても止める', (label, draft) => {
    expect(blankFieldsMessage(original, draft)).toBe(`${label}を入力してください`);
  });

  it('元から空だった項目が空のままなら止めない。回答納期を消すのも止めない', () => {
    const blankOriginal = editLine(1, { quantity: null, productId: null, replyDate: '2026-12-15' });
    expect(
      blankFieldsMessage(blankOriginal, editLine(1, { quantity: null, productId: null })),
    ).toBeNull();
  });

  it('品番がある明細の数量が空なら、元から空でも止める (在庫係が引き当てられない)', () => {
    const noQuantity = editLine(2, { quantity: null });
    expect(blankFieldsMessage(noQuantity, noQuantity)).toBe('2行目の数量を入力してください');
    // 品番を選んだ明細も同じ
    const unmatched = editLine(2, { quantity: null, productId: null });
    expect(blankFieldsMessage(unmatched, noQuantity)).toBe('2行目の数量を入力してください');
    // 空にした項目とまとめて、行の順に 1 回ずつ挙げる
    expect(
      blankFieldsMessage(original, {
        ...editLine(2, { quantity: null }),
        header: { ...original.header, orderNumber: null },
      }),
    ).toBe('注文番号、2行目の数量を入力してください');
  });
});

describe('rejectReasonError (差し戻しの理由)', () => {
  it('空か空白だけなら、入力を求める', () => {
    expect(rejectReasonError('')).toBe('差し戻す理由を入力してください');
    expect(rejectReasonError('   ')).toBe('差し戻す理由を入力してください');
    expect(rejectReasonError('取引先に確認します')).toBeNull();
  });
});
