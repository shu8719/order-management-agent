import type { Product, ProductInput } from '../data/data-source';

// 品番マスタの CSV (一括登録)。1 行目は見出しで、列は 品番,品名,単位,単価,種類,製作日数。
// 値にカンマや引用符を含む CSV は扱わない (品番マスタの値にカンマは無い前提)。

export interface ProductRow {
  /** 見出しを 1 行目とした行番号 */
  readonly rowNo: number;
  readonly code: string;
  readonly name: string;
  readonly unit: string;
  readonly unitPrice: number | null;
  readonly kind: 'stock' | 'make_to_order';
  readonly leadTimeDays: number | null;
}

export interface CsvRowError {
  /** 見出しを 1 行目とした行番号 */
  readonly rowNo: number;
  readonly reason: string;
}

export const productCsvHeader = ['品番', '品名', '単位', '単価', '種類', '製作日数'];

const kinds: Record<string, ProductRow['kind']> = { 在庫品: 'stock', 受注生産品: 'make_to_order' };

function optionalNumber(value: string): number | null | 'invalid' {
  if (value === '') return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : 'invalid';
}

type Cells = readonly [string, string, string, string, string, string];

// 足りない列は空として、6 列にそろえる
function padded(cells: readonly string[]): Cells {
  const cell = (index: number) => cells[index] ?? '';
  return [cell(0), cell(1), cell(2), cell(3), cell(4), cell(5)];
}

// 単価と製作日数を読む。数でなければ理由の文を返す
function parseNumbers(
  price: string,
  lead: string,
): Pick<ProductRow, 'unitPrice' | 'leadTimeDays'> | string {
  const unitPrice = optionalNumber(price);
  if (unitPrice === 'invalid') return '単価が数ではありません';
  const leadTimeDays = optionalNumber(lead);
  if (leadTimeDays === 'invalid') return '製作日数が数ではありません';
  return { unitPrice, leadTimeDays };
}

// 1 行を読む。読めなければ理由の文を返す
function parseRow(cells: readonly string[]): Omit<ProductRow, 'rowNo'> | string {
  const [code, name, unit, price, kind, lead] = padded(cells);
  if (code === '') return '品番がありません';
  const numbers = parseNumbers(price, lead);
  if (typeof numbers === 'string') return numbers;
  const parsedKind = kinds[kind];
  if (!parsedKind) return '種類は「在庫品」か「受注生産品」にしてください';
  return { code, name, unit, kind: parsedKind, ...numbers };
}

/** CSV を読み、登録できる行と、読めなかった行 (行番号と理由) に分ける。 */
export function parseProductCsv(text: string): {
  products: ProductRow[];
  errors: CsvRowError[];
} {
  const lines = text.split(/\r?\n/).map((line) => line.split(',').map((cell) => cell.trim()));
  const [header, ...rows] = lines;
  if (header?.join(',') !== productCsvHeader.join(',')) {
    return {
      products: [],
      errors: [{ rowNo: 1, reason: `見出しの行は「${productCsvHeader.join(',')}」にしてください` }],
    };
  }
  const products: ProductRow[] = [];
  const errors: CsvRowError[] = [];
  rows.forEach((cells, index) => {
    if (cells.every((cell) => cell === '')) return;
    const rowNo = index + 2;
    const parsed = parseRow(cells);
    if (typeof parsed === 'string') errors.push({ rowNo, reason: parsed });
    else products.push({ rowNo, ...parsed });
  });
  return { products, errors };
}

/** CSV の行を、登録する品番 (PUT /products の 1 件) にする */
export function productInputOf(row: ProductRow): ProductInput {
  return {
    code: row.code,
    name: row.name,
    unit: row.unit,
    unit_price: row.unitPrice,
    kind: row.kind,
    lead_time_days: row.leadTimeDays,
  };
}

/**
 * 登録する品番を品番マスタに重ねる (架空データ版の登録。本物版ではサーバーが行う)。
 * 同じ品番は ID を保って上書きし、送らなかった品番は残し、新しい品番は後ろに足す。
 */
export function mergeProducts(
  current: readonly Product[],
  inputs: readonly ProductInput[],
): Product[] {
  const byCode = new Map(inputs.map((input) => [input.code, input]));
  const updated = current.map((product) => {
    const input = byCode.get(product.code);
    return input ? { id: product.id, ...input } : product;
  });
  const known = new Set(current.map((product) => product.code));
  const added = inputs
    .filter((input) => !known.has(input.code))
    .map((input) => ({ id: `product-${input.code}`, ...input }));
  return [...updated, ...added];
}
