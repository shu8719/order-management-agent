import { mergeProducts } from '../domain/product-csv';
import type {
  Customer,
  DataSource,
  InventoryImportDraft,
  OrderDetail,
  Product,
  TenantSettings,
  User,
} from './data-source';
import { ImportConflictError, InvalidRowsError, InviteError, LastAdminError } from './data-source';
import {
  applyStock,
  checkRows,
  draftFromCsv,
  fixtureSettings,
  fixtureStock,
  fixtureUsers,
  inventoryRows,
  isLastAdmin,
  readInventoryFile,
} from './fixture-master';
import { fixtureCustomers, fixtureProducts } from './fixture-orders';

// 架空データ版の入口のうち、品番マスタ・在庫・設定・取引先・利用者を受け持つ部分。

type MasterMethods = Pick<
  DataSource,
  | 'listCustomers'
  | 'putCustomers'
  | 'listProducts'
  | 'putProducts'
  | 'listInventory'
  | 'putInventory'
  | 'createInventoryImport'
  | 'applyInventoryImport'
  | 'discardInventoryImport'
  | 'getSettings'
  | 'putSettings'
  | 'listUsers'
  | 'inviteUser'
  | 'deactivateUser'
>;

interface MasterContext {
  readonly now: () => Temporal.Instant;
  /** CSV 出力に入っていた注文の明細 (仮引当を片付けるのに使う) */
  readonly exportedLines: (exportIds: readonly string[]) => readonly OrderDetail['lines'][number][];
  readonly markReflected: (exportIds: readonly string[], importId: string) => void;
}

function today(now: Temporal.Instant): Temporal.PlainDate {
  return now.toZonedDateTimeISO('Asia/Tokyo').toPlainDate();
}

// 品目ごとに、片付ける仮引当の数を足し合わせる
function releasedByProduct(lines: readonly OrderDetail['lines'][number][]): Map<string, number> {
  const released = new Map<string, number>();
  for (const line of lines) {
    if (line.product_id) {
      released.set(
        line.product_id,
        (released.get(line.product_id) ?? 0) + (line.allocated_quantity ?? 0),
      );
    }
  }
  return released;
}

export function createMasterStore(context: MasterContext): MasterMethods {
  let products: readonly Product[] = fixtureProducts;
  let stock = fixtureStock(products, today(context.now()));
  let customers: readonly Customer[] = fixtureCustomers;
  let settings: TenantSettings = fixtureSettings;
  let users: readonly User[] = fixtureUsers;
  const drafts = new Map<string, InventoryImportDraft>();

  // 本物版と同じく、下書きでなければ invalid_state、版が違えば version_conflict (409)
  function openDraft(id: string, version: number): InventoryImportDraft {
    const draft = drafts.get(id);
    if (!draft || draft.status !== 'draft') throw new ImportConflictError('invalid_state');
    if (draft.version !== version) throw new ImportConflictError('version_conflict');
    return draft;
  }

  function settle(draft: InventoryImportDraft, change: Partial<InventoryImportDraft>) {
    const next = { ...draft, ...change, version: draft.version + 1 };
    drafts.set(draft.id, next);
    return next;
  }

  function setUser(uid: string, patch: Partial<User>): User {
    const user = users.find((u) => u.uid === uid);
    if (!user) throw new Error(`利用者 ${uid} が無い`);
    const next = { ...user, ...patch };
    users = users.map((u) => (u.uid === uid ? next : u));
    return next;
  }

  return {
    listCustomers: async () => customers,
    // backend と同じく、コードで入れるか更新し、送らなかった取引先は残す
    putCustomers: async (next) => {
      checkRows(next, { codes: true, text: ['name'], numbers: [] });
      for (const input of next) {
        const row = { ...input, code: input.code.trim(), name: input.name.trim() };
        const known = customers.find((c) => c.code === row.code);
        customers = known
          ? customers.map((c) => (c === known ? { id: c.id, ...row } : c))
          : [...customers, { id: `customer-${row.code}`, ...row }];
      }
      return customers;
    },
    listProducts: async () => products,
    // backend と同じく、品番で入れるか更新し、送らなかった品番は残す
    putProducts: async (next) => {
      checkRows(next, {
        codes: true,
        text: ['name', 'unit'],
        numbers: ['unit_price', 'lead_time_days'],
      });
      products = mergeProducts(
        products,
        next.map((p) => ({ ...p, code: p.code.trim(), name: p.name.trim(), unit: p.unit.trim() })),
      );
      // 新しい在庫品には、在庫 0 の行を足す (在庫数は在庫の取り込みで入れる)
      const asOf = today(context.now()).toString();
      for (const product of products) {
        if (product.kind === 'stock' && !stock.has(product.id))
          stock.set(product.id, { onHand: 0, asOf, provisional: 0, incoming: [] });
      }
      return products;
    },
    listInventory: async (q) => inventoryRows(products, stock, q),
    putInventory: async (edits) => {
      checkRows(edits, { text: [], numbers: ['on_hand'] });
      const unknown = edits.findIndex((e) => !products.some((p) => p.id === e.product_id));
      if (unknown >= 0)
        throw new InvalidRowsError([{ index: unknown, field: 'product_id', type: 'value_error' }]);
      const asOf = today(context.now()).toString();
      for (const edit of edits) {
        const state = stock.get(edit.product_id) ?? { provisional: 0, incoming: [] };
        stock.set(edit.product_id, { ...state, onHand: edit.on_hand, asOf });
      }
    },
    createInventoryImport: async (file) => {
      const id = `import-${drafts.size + 1}`;
      const draft = draftFromCsv(
        id,
        file.name,
        await readInventoryFile(file),
        products,
        stock,
        context.now(),
      );
      drafts.set(id, draft);
      return draft;
    },
    applyInventoryImport: async (id, request) => {
      const draft = openDraft(id, request.version);
      const asOf = today(context.now()).toString();
      stock = applyStock(
        stock,
        request,
        releasedByProduct(context.exportedLines(request.reflected_export_ids)),
        asOf,
      );
      context.markReflected(request.reflected_export_ids, id);
      return settle(draft, {
        rows: [...request.rows],
        as_of: request.as_of ?? context.now().toString(),
        status: 'applied',
        applied_at: context.now().toString(),
        reflected_export_ids: [...request.reflected_export_ids],
      });
    },
    discardInventoryImport: async (id, version) =>
      settle(openDraft(id, version), { status: 'discarded' }),
    getSettings: async () => settings,
    putSettings: async (next) => (settings = next),
    listUsers: async () => users,
    inviteUser: async (input) => {
      // 本物版と同じく、登録済みのメールアドレスは断る (409 conflict)
      if (users.some((u) => u.email === input.email)) throw new InviteError('conflict');
      const user: User = {
        uid: `invited-${users.length + 1}`,
        display_name: input.display_name,
        email: input.email,
        role: input.role,
        active: true,
      };
      users = [...users, user];
      return user;
    },
    deactivateUser: async (uid) => {
      if (isLastAdmin(users, uid)) throw new LastAdminError();
      return setUser(uid, { active: false });
    },
  };
}
