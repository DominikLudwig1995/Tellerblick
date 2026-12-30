// Meals wait here until the server has them: a photo taken without a connection is never lost.
import { api, ApiError, type NewMeal } from "./api";

const DB = "tellerblick";
const STORE = "outbox";

function open(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const request = indexedDB.open(DB, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE, { keyPath: "clientId" });
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error);
  });
}

async function run<T>(mode: IDBTransactionMode, work: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await open();
  try {
    return await new Promise<T>((resolve, reject) => {
      const transaction = db.transaction(STORE, mode);
      const request = work(transaction.objectStore(STORE));
      // complete, not success: only then the photo is really on the disk
      transaction.oncomplete = () => resolve(request.result);
      transaction.onerror = transaction.onabort = () => reject(transaction.error);
    });
  } finally {
    db.close();
  }
}

export const queue = {
  add: (meal: NewMeal) => run("readwrite", (s) => s.put(meal)),
  all: () => run<NewMeal[]>("readonly", (s) => s.getAll()),
  remove: (clientId: string) => run("readwrite", (s) => s.delete(clientId)),
};

export interface FlushResult {
  sent: number;
  /** Meals the server refuses for good, with the reason. */
  rejected: string[];
  /** Why sending stopped; the rest stays in the queue. */
  stopped: ApiError | null;
}

let running: Promise<FlushResult> | null = null;

async function send(): Promise<FlushResult> {
  const result: FlushResult = { sent: 0, rejected: [], stopped: null };
  // Again from the start until it is empty: something may have been added meanwhile.
  for (let meals = await queue.all(); meals.length && !result.stopped; meals = await queue.all()) {
    for (const meal of meals) {
      try {
        await api.create(meal);
        result.sent += 1;
      } catch (error) {
        if (!(error instanceof ApiError) || error.kind !== "rejected") {
          result.stopped = error instanceof ApiError ? error : new ApiError("server", String(error));
          break;
        }
        result.rejected.push(error.message);
      }
      await queue.remove(meal.clientId);
    }
  }
  return result;
}

/** Sends everything that waits; calls while it runs share the same run. */
export function flush(): Promise<FlushResult> {
  running ??= send().finally(() => {
    running = null;
  });
  return running;
}
