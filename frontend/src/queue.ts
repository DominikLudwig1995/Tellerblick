// Meals wait here until the server has them: a photo taken without a connection is never lost.
import { api, ApiError, type NewMeal, sendChanges, type Sent } from "./api";
import { run } from "./store";

export const queue = {
  add: (meal: NewMeal) => run("outbox", "readwrite", (s) => s.put(meal)),
  all: () => run<NewMeal[]>("outbox", "readonly", (s) => s.getAll()),
  remove: (clientId: string) => run("outbox", "readwrite", (s) => s.delete(clientId)),
};

let running: Promise<Sent> | null = null;
let again = false;

async function send(result: Sent): Promise<void> {
  const changed = await sendChanges();
  result.sent += changed.sent;
  result.rejected.push(...changed.rejected);
  result.stopped = changed.stopped;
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
}

async function loop(): Promise<Sent> {
  const result: Sent = { sent: 0, rejected: [], stopped: null };
  try {
    // "Back online" or a new meal may arrive while an attempt is ending: then one more round.
    do {
      again = false;
      await send(result);
    } while (again);
    return result;
  } finally {
    running = null; // in the same step as the check above, so no call gets lost in between
  }
}

/** Sends everything that waits. Calls while it runs share the same run and cause one more round. */
export function flush(): Promise<Sent> {
  if (running) again = true;
  else running = loop();
  return running;
}
