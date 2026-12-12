/**
 * Entries made on the phone without a connection wait here (in the browser's
 * IndexedDB, on the phone only) and are sent as soon as it is back online.
 */
import { uploadAttachment } from "./api/attachments";
import { ledgerApi, type TxnInput } from "./api/ledger";

interface Pending {
  id?: number;
  txn: TxnInput;
  photo?: Blob;
  filename?: string;
  queuedAt: string;
}

const DB = "fm-offline";
const STORE = "pending";

function open(): Promise<IDBDatabase> {
  return new Promise((ok, fail) => {
    const req = indexedDB.open(DB, 1);
    req.onupgradeneeded = () => req.result.createObjectStore(STORE, { keyPath: "id", autoIncrement: true });
    req.onsuccess = () => ok(req.result);
    req.onerror = () => fail(req.error);
  });
}

async function tx<T>(mode: IDBTransactionMode, fn: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  return new Promise((ok, fail) => {
    const r = fn(db.transaction(STORE, mode).objectStore(STORE));
    r.onsuccess = () => ok(r.result);
    r.onerror = () => fail(r.error);
  });
}

export const queue = {
  add: (p: Omit<Pending, "id" | "queuedAt">) => tx("readwrite", (s) => s.add({ ...p, queuedAt: new Date().toISOString() })),
  all: () => tx<Pending[]>("readonly", (s) => s.getAll() as IDBRequest<Pending[]>),
  remove: (id: number) => tx("readwrite", (s) => s.delete(id)),
};

export function isNetworkError(e: unknown): boolean {
  return e instanceof TypeError || !navigator.onLine;
}

let flushing = false;

/** Sends what is waiting. Returns how many were sent. */
export async function flushQueue(): Promise<number> {
  if (flushing || !navigator.onLine || typeof indexedDB === "undefined") return 0;
  flushing = true;
  let sent = 0;
  try {
    for (const p of await queue.all()) {
      const txn = await ledgerApi.createTxn(p.txn);
      if (p.photo) await uploadAttachment(p.photo, p.filename ?? "receipt.jpg", { txnId: txn.id, read: false });
      await queue.remove(p.id!);
      sent++;
    }
  } catch {
    /* try again next time */
  } finally {
    flushing = false;
  }
  return sent;
}
