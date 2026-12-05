// The singing queue, for the browser tests that run a night: the stack is shared by the run's tests, so a night starts
// from an empty queue.
import { expect } from "@playwright/test";

/** Empty the queue as a host (`request` is a host's): remove every waiting turn and end the one being sung. */
export async function clearQueue(request) {
  for (;;) {
    const { turns } = await (await request.get("/api/v1/queue")).json();
    if (turns.length === 0) return;
    for (const turn of turns.filter((t) => t.status !== "singing")) expect((await request.delete(`/api/v1/queue/${turn.entry_id}`)).status()).toBe(204);
    if (turns.some((t) => t.status === "singing")) await request.post("/api/v1/queue/next");
  }
}
