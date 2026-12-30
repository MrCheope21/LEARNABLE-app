import type { Schemas } from "../../api/client";
import { review } from "../../api/endpoints";
import { tokenStore } from "../../api/token";

/**
 * Courses kept on this device for reviewing without a network, and the answers given offline
 * that still have to reach the server. Both live in localStorage (a pack of a few hundred
 * questions is well under its limit); everything here survives a reload and works offline.
 * Each entry belongs to the account that made it: the next person on the device never sees it.
 */
export type Pack = Schemas["OfflinePack"];
export type QueuedAnswer = Schemas["OfflineAnswer"] & { course_id: string };

const PACKS = "recallable.offline.packs";
const QUEUE = "recallable.offline.queue";
/** Entries from before accounts were told apart have no owner and are anybody's. */
interface Owned {
  owner?: string | null;
}
const mine = (entry: Owned) => entry.owner == null || entry.owner === tokenStore.userId();

const listeners = new Set<() => void>();

function read<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : fallback;
  } catch {
    return fallback;
  }
}

function write(key: string, value: unknown): boolean {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    listeners.forEach((listener) => listener());
    return true;
  } catch {
    return false; // storage full or blocked
  }
}

export function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

const allPacks = () => read<Record<string, Pack & Owned>>(PACKS, {});
const allAnswers = () => read<(QueuedAnswer & Owned)[]>(QUEUE, []);

export function packs(): Record<string, Pack> {
  return Object.fromEntries(Object.entries(allPacks()).filter(([, pack]) => mine(pack)));
}

export function packOf(courseId: string): Pack | null {
  return packs()[courseId] ?? null;
}

/** Downloads (or refreshes) a course's pack. False when the device has no room for it. */
export async function download(courseId: string): Promise<boolean> {
  const pack = await review.offlinePack(courseId);
  return write(PACKS, { ...allPacks(), [courseId]: { ...pack, owner: tokenStore.userId() } });
}

export function forget(courseId: string): void {
  const next = allPacks();
  delete next[courseId];
  write(PACKS, next);
}

/** Signing out: the account's courses leave the device. Answers still to be sent stay, for when
 * their owner is back. */
export function forgetAll(): void {
  write(PACKS, Object.fromEntries(Object.entries(allPacks()).filter(([, pack]) => !mine(pack))));
}

/** The account is gone: nobody will send its answers. */
export function discardAnswers(): void {
  write(QUEUE, allAnswers().filter((answer) => !mine(answer)));
}

export function queue(): QueuedAnswer[] {
  return allAnswers().filter(mine);
}

/** Questions already answered offline (and not yet sent) are not asked again. */
export function answeredIds(courseId: string): Set<string> {
  return new Set(queue().filter((a) => a.course_id === courseId).map((a) => a.learning_item_id));
}

export function enqueue(answer: Omit<QueuedAnswer, "client_id" | "answered_at">): void {
  const id = typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
  write(QUEUE, [...allAnswers(), { ...answer, owner: tokenStore.userId(), client_id: id.replace(/[^A-Za-z0-9_-]/g, ""), answered_at: new Date().toISOString() }]);
}

let syncing: Promise<number> | null = null;

/**
 * Sends the queued answers, course by course. Sent ones leave the queue whether they were
 * applied or skipped (the server decides, and a resend is harmless). Returns how many were
 * applied; on a network error the rest stays queued for next time.
 */
export function sync(): Promise<number> {
  // Cleared after the assignment: with nothing to send, the work is over before it.
  syncing ??= sendAll().finally(() => {
    syncing = null;
  });
  return syncing;
}

async function sendAll(): Promise<number> {
  let applied = 0;
  const byCourse = new Map<string, QueuedAnswer[]>();
  for (const answer of queue()) byCourse.set(answer.course_id, [...(byCourse.get(answer.course_id) ?? []), answer]);
  for (const [courseId, answers] of byCourse) {
    try {
      const result = await review.offlineSync(
        courseId,
        answers.map(({ course_id: _course, owner: _owner, ...rest }: QueuedAnswer & Owned) => rest),
      );
      applied += result.applied;
      const sent = new Set(answers.map((a) => a.client_id));
      write(QUEUE, allAnswers().filter((a) => !sent.has(a.client_id)));
      // The schedule moved: the pack's due dates are stale, refresh it while online.
      if (packOf(courseId)) await download(courseId).catch(() => undefined);
    } catch {
      // Offline again, or the server refused: keep them for the next try.
    }
  }
  return applied;
}
