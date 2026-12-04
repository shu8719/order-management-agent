import { tokyoDateOf } from '../time/tokyo-time';
import {
  ImportRejectedError,
  InvalidRowsError,
  type ApplyImportRequest,
  type InventoryImportDraft,
  type InventoryRow,
  type Product,
  type RowFieldError,
  type TenantSettings,
  type User,
} from './data-source';

// 架空データ版の在庫・在庫の取り込み・設定・利用者。本物版ではサーバーが行う。

export interface StockState {
  readonly onHand: number;
  readonly asOf: string;
  readonly provisional: number;
  readonly incoming: readonly { readonly date: string; readonly quantity: number }[];
}

/** 在庫品ごとの在庫 (架空)。品番の並びで決まった値にする。受注生産品は在庫を持たない */
export function fixtureStock(
  products: readonly Product[],
  today: Temporal.PlainDate,
): Map<string, StockState> {
  return new Map(
    products
      .filter((product) => product.kind === 'stock')
      .map((product, index) => [
        product.id,
        {
          onHand: [1200, 300, 800, 3000, 450, 60, 900][index % 7] ?? 100,
          asOf: today.subtract({ days: 1 }).toString(),
          provisional: [160, 40, 200, 400, 30, 20, 80][index % 7] ?? 0,
          incoming:
            index % 3 === 0
              ? [{ date: today.add({ days: 5 + index }).toString(), quantity: 500 }]
              : [],
        },
      ]),
  );
}

/** 品番マスタ・在庫の一覧。品番・品名で探す。 */
export function inventoryRows(
  products: readonly Product[],
  stock: ReadonlyMap<string, StockState>,
  q: string,
): InventoryRow[] {
  const text = q.trim();
  return products
    .filter((p) => text === '' || p.code.includes(text) || p.name.includes(text))
    .map((product) => rowOf(product, stock.get(product.id)));
}

// 在庫を持たない品目 (受注生産品) は、在庫数・時点・仮引当を null にする
function rowOf(product: Product, state: StockState | undefined): InventoryRow {
  if (!state) return { product, onHand: null, asOf: null, provisional: null, incoming: [] };
  return { product, ...state };
}

// Excel は解析しない (計画の Non-Goals)。架空データ版は、見本の差分を返す
const excelSample =
  '品番,在庫数\nHB-M8-30,1500\nHN-M8,760\nWS-8,2950\nXX-404,10\nSP-12,数えていない';

function isExcel(name: string): boolean {
  return /\.xlsx$/i.test(name);
}

// 見出しの次からの行。空のファイルや見出しの無いファイルは、本物版と同じく断る
function dataLinesOf(text: string): string[] {
  const [header = '', ...lines] = text.split(/\r?\n/);
  const hasHeader = ['品番', '在庫数'].every((name) => header.includes(name));
  if (text.trim() === '') throw new ImportRejectedError('empty');
  if (!hasHeader) throw new ImportRejectedError('no_header');
  if (lines.every((line) => line.trim() === '')) throw new ImportRejectedError('empty');
  return lines;
}

/**
 * 在庫表の CSV (1 行目は見出し、列は 品番,在庫数) から、差分の下書きを作る。
 * 本物版と同じく、ファイル全体を断るときは ImportRejectedError (空・見出しが無い)
 */
export function draftFromCsv(
  id: string,
  fileName: string,
  text: string,
  products: readonly Product[],
  stock: ReadonlyMap<string, StockState>,
  now: Temporal.Instant,
): InventoryImportDraft {
  const lines = dataLinesOf(text);
  const draft: InventoryImportDraft = {
    id,
    as_of: null,
    status: 'draft',
    file_name: fileName,
    version: 1,
    created_at: now.toString(),
    applied_at: null,
    reflected_export_ids: [],
    rows: [],
    unknown_codes: [],
    unreadable_rows: [],
  };
  lines.forEach((raw, index) => {
    if (raw.trim() === '') return;
    const line = readStockLine(raw);
    const product = line && products.find((p) => p.code === line.code);
    if (!line) draft.unreadable_rows.push({ row_no: index + 2, raw, reason: '読み取れない行' });
    else if (!product) draft.unknown_codes.push(line.code);
    else draft.rows.push(diffRow(product, line.quantity, stock));
  });
  return draft;
}

// 在庫表の 1 行 (品番,在庫数) を読む。品番が空か、在庫数が整数でなければ null
function readStockLine(raw: string): { code: string; quantity: number } | null {
  const [code, count] = raw.split(',').map((cell) => cell.trim());
  const quantity = Number(count);
  if (!code || !count || !Number.isInteger(quantity)) return null;
  return { code, quantity };
}

function diffRow(product: Product, quantity: number, stock: ReadonlyMap<string, StockState>) {
  return {
    product_id: product.id,
    product_code: product.code,
    current: stock.get(product.id)?.onHand ?? null,
    new: quantity,
    unchanged: (stock.get(product.id)?.onHand ?? null) === quantity,
  };
}

/** ファイルの中身 (CSV の文字列)。CSV と .xlsx 以外 (古い .xls を含む) は ImportRejectedError */
export async function readInventoryFile(file: File): Promise<string> {
  if (isExcel(file.name)) return excelSample;
  if (!/\.csv$/i.test(file.name)) throw new ImportRejectedError('unsupported_type');
  return file.text();
}

/** 反映する。在庫数を置き換え、反映済みの CSV 出力に入っていた分だけ仮引当を減らす。
 * 時点 (`as_of`) が無ければ `asOf` (今日) にする。 */
export function applyStock(
  stock: ReadonlyMap<string, StockState>,
  request: ApplyImportRequest,
  releasedByProduct: ReadonlyMap<string, number>,
  asOf: string,
): Map<string, StockState> {
  const next = new Map(stock);
  const update = (productId: string | null, change: (state: StockState) => StockState) => {
    const state = productId === null ? undefined : next.get(productId);
    if (productId !== null && state) next.set(productId, change(state));
  };
  for (const row of request.rows) {
    update(row.product_id, (state) => ({
      ...state,
      onHand: row.new,
      asOf: request.as_of ? tokyoDateOf(request.as_of) : asOf,
    }));
  }
  for (const [productId, released] of releasedByProduct) {
    update(productId, (state) => ({
      ...state,
      provisional: Math.max(0, state.provisional - released),
    }));
  }
  return next;
}

export const fixtureSettings: TenantSettings = {
  csv_columns: ['受付番号', '取引先', '注文番号', '品番', '品名', '数量', '単位', '回答納期'],
  csv_encoding: 'shift_jis',
  inventory_column_map: {},
  manage_inventory: true,
  review_criteria: {
    extraction_confidence_min: 0.85,
    match_similarity_min: 0.5,
    match_margin_min: 0.05,
    quantity_ratio_max: 5,
  },
};

export const fixtureUsers: readonly User[] = [
  {
    uid: 'fixture-admin',
    display_name: '鈴木 一郎',
    email: 'suzuki@example.com',
    role: 'admin',
    active: true,
  },
  {
    uid: 'fixture-approver',
    display_name: '佐藤 花子',
    email: 'sato@example.com',
    role: 'approver',
    active: true,
  },
  {
    uid: 'fixture-viewer',
    display_name: '高橋 健',
    email: 'takahashi@example.com',
    role: 'viewer',
    active: true,
  },
  {
    uid: 'fixture-retired',
    display_name: '田中 誠',
    email: 'tanaka@example.com',
    role: 'approver',
    active: false,
  },
];

/** 停止すると、有効な管理者がいなくなるか (409 last_admin) */
export function isLastAdmin(users: readonly User[], uid: string): boolean {
  const admins = users.filter((u) => u.role === 'admin' && u.active);
  return admins.length === 1 && admins[0]?.uid === uid;
}

/**
 * 登録する行を、backend (masters/service.py) と同じ規則で確かめる。code は前後の空白を除いて比べ、
 * 大文字小文字を区別する。空・重なり、空の文字の項目、0 未満や整数でない数は行の誤り (InvalidRowsError)。
 */
export function checkRows(
  rows: readonly Readonly<Record<string, unknown>>[],
  fields: {
    readonly codes?: boolean;
    readonly text: readonly string[];
    readonly numbers: readonly string[];
  },
): void {
  const errors = [
    ...(fields.codes ? codeErrors(rows) : []),
    ...rows.flatMap((row, index) => fieldErrors(row, index, fields)),
  ];
  if (errors.length > 0) throw new InvalidRowsError(errors);
}

const valueError = (index: number, field: string): RowFieldError => ({
  index,
  field,
  type: 'value_error',
});

// 品番・コードが空か、前の行と重なる行
function codeErrors(rows: readonly Readonly<Record<string, unknown>>[]): RowFieldError[] {
  const seen = new Set<string>();
  return rows.flatMap((row, index) => {
    const code = String(row['code'] ?? '').trim();
    const bad = code === '' || seen.has(code);
    seen.add(code);
    return bad ? [valueError(index, 'code')] : [];
  });
}

function isBadNumber(value: unknown): boolean {
  if (value === null || value === undefined) return false;
  return !(Number.isInteger(value) && Number(value) >= 0);
}

// 空の文字の項目と、0 未満や整数でない数の項目
function fieldErrors(
  row: Readonly<Record<string, unknown>>,
  index: number,
  fields: { readonly text: readonly string[]; readonly numbers: readonly string[] },
): RowFieldError[] {
  const blank = fields.text.filter((field) => String(row[field] ?? '').trim() === '');
  const bad = fields.numbers.filter((field) => isBadNumber(row[field]));
  return [...blank, ...bad].map((field) => valueError(index, field));
}
