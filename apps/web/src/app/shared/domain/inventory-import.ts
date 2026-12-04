import type { components } from '../contract/api';

// 在庫の取り込みの手順。ファイルを選ぶ → 入口が返した差分を確かめて直す → 反映する。
// 反映するまでは、入口には差分の下書きがあるだけで、在庫も仮引当も変わらない。

export type InventoryDraft = components['schemas']['InventoryImportDraft'];
type DiffRow = components['schemas']['InventoryDiffRow'];
type ApplyRequest = components['schemas']['ApplyImportRequest'];

export type ImportState =
  | { readonly step: 'select' }
  | {
      readonly step: 'review';
      readonly draft: InventoryDraft;
      /** 人が直した差分 (新しい在庫数) */
      readonly rows: readonly DiffRow[];
      readonly asOf: string;
      /** 「この在庫表に反映済みの CSV 出力」として選んだ出力 */
      readonly reflectedExportIds: readonly string[];
    }
  | { readonly step: 'applied'; readonly draft: InventoryDraft };

export type ImportAction =
  | {
      readonly type: 'draft/received';
      readonly draft: InventoryDraft;
      /** 今 (既定は時計の今。テストで固定する) */
      readonly now?: Temporal.Instant;
    }
  | { readonly type: 'row/changed'; readonly productCode: string; readonly value: number }
  | { readonly type: 'asOf/changed'; readonly value: string }
  | { readonly type: 'export/toggled'; readonly exportId: string; readonly checked: boolean }
  | { readonly type: 'applied' }
  | { readonly type: 'cancelled' };

export const initialImport: ImportState = { step: 'select' };

const timeZone = 'Asia/Tokyo';

/** 東京の日時を「年-月-日T時:分」(datetime-local の値) にする */
function tokyoMinutes(time: Temporal.ZonedDateTime): string {
  return time.toPlainDateTime().toString({ smallestUnit: 'minute' });
}

/** 在庫数の時点の初期値。下書きに時点があればそれ、無ければ今 (東京) */
function initialAsOf(draft: InventoryDraft, now: Temporal.Instant): string {
  const instant = draft.as_of === null ? now : Temporal.Instant.from(draft.as_of);
  return tokyoMinutes(instant.toZonedDateTimeISO(timeZone));
}

/** 画面の時点 (東京の「年-月-日T時:分」) を、オフセット付きの ISO 日時 (+09:00) にする */
function asOfRequest(asOf: string): string {
  return Temporal.PlainDateTime.from(asOf).toZonedDateTime(timeZone).toString({
    timeZoneName: 'never',
    smallestUnit: 'second',
  });
}

function toggle(ids: readonly string[], id: string, checked: boolean): string[] {
  const rest = ids.filter((existing) => existing !== id);
  return checked ? [...rest, id] : rest;
}

// 差分の確認の段階でだけ受ける操作
function reviewReducer(
  state: Extract<ImportState, { step: 'review' }>,
  action: ImportAction,
): ImportState {
  switch (action.type) {
    case 'row/changed':
      return {
        ...state,
        rows: state.rows.map((row) =>
          row.product_code === action.productCode
            ? { ...row, new: action.value, unchanged: row.current === action.value }
            : row,
        ),
      };
    case 'asOf/changed':
      return { ...state, asOf: action.value };
    case 'export/toggled':
      return {
        ...state,
        reflectedExportIds: toggle(state.reflectedExportIds, action.exportId, action.checked),
      };
    case 'applied':
      return { step: 'applied', draft: state.draft };
    default:
      return state;
  }
}

export function importReducer(state: ImportState, action: ImportAction): ImportState {
  if (action.type === 'cancelled') return initialImport;
  if (action.type === 'draft/received') {
    const { draft } = action;
    return {
      step: 'review',
      draft,
      rows: draft.rows,
      asOf: initialAsOf(draft, action.now ?? Temporal.Now.instant()),
      reflectedExportIds: [],
    };
  }
  return state.step === 'review' ? reviewReducer(state, action) : state;
}

/** 反映のリクエスト (直した差分と、選んだ CSV 出力)。 */
export function applyRequestOf(state: Extract<ImportState, { step: 'review' }>): ApplyRequest {
  return {
    version: state.draft.version,
    as_of: asOfRequest(state.asOf),
    rows: [...state.rows],
    reflected_export_ids: [...state.reflectedExportIds],
  };
}

/** 反映を押せるか。新しい在庫数がどれも 0 以上の整数で、時点の日時があり、反映する行があるとき。 */
export function canApply(state: ImportState): boolean {
  if (state.step !== 'review' || state.asOf === '' || state.rows.length === 0) return false;
  return state.rows.every((row) => Number.isInteger(row.new) && row.new >= 0);
}
