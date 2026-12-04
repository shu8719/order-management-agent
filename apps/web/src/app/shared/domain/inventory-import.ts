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
  | { readonly type: 'draft/received'; readonly draft: InventoryDraft }
  | { readonly type: 'row/changed'; readonly productCode: string; readonly value: number }
  | { readonly type: 'asOf/changed'; readonly value: string }
  | { readonly type: 'export/toggled'; readonly exportId: string; readonly checked: boolean }
  | { readonly type: 'applied' }
  | { readonly type: 'cancelled' };

export const initialImport: ImportState = { step: 'select' };

function today(): string {
  return Temporal.Now.plainDateISO('Asia/Tokyo').toString();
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
          row.product_code === action.productCode ? { ...row, new: action.value } : row,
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
      asOf: draft.as_of ?? today(),
      reflectedExportIds: [],
    };
  }
  return state.step === 'review' ? reviewReducer(state, action) : state;
}

/** 反映のリクエスト (直した差分と、選んだ CSV 出力)。 */
export function applyRequestOf(state: Extract<ImportState, { step: 'review' }>): ApplyRequest {
  return {
    version: state.draft.version,
    as_of: state.asOf,
    rows: [...state.rows],
    reflected_export_ids: [...state.reflectedExportIds],
  };
}

/** 反映を押せるか。新しい在庫数がどれも 0 以上の整数で、時点の日付があり、反映する行があるとき。 */
export function canApply(state: ImportState): boolean {
  if (state.step !== 'review' || state.asOf === '' || state.rows.length === 0) return false;
  return state.rows.every((row) => Number.isInteger(row.new) && row.new >= 0);
}
