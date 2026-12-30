import type { QueryClient } from "@tanstack/react-query";
import { tokenStore } from "../api/client";
import { auth, dashboard, notifications } from "../api/endpoints";
import { dashboardKey, inboxKey, meKey } from "../api/queryKeys";

/** Pages that must survive a reload: they work signed out, or without a network. */
const KEEP_ON_RELOAD = /^\/(reset-password|privacy|offline)(\/|$)/;

/**
 * The app always starts from the dashboard: reloading it (or a phone bringing back a tab it had
 * put to sleep) doesn't return to the page that was open. A link opened on purpose (a
 * notification, a shared course, the way back from a payment) still leads where it says.
 */
export function startAtDashboard(): void {
  if (cameFromRecovery()) return;
  const { pathname } = window.location;
  if (pathname === "/") return; // already there: an invitation's code stays in the address
  const [navigation] = performance.getEntriesByType("navigation") as PerformanceNavigationTiming[];
  // "Back" from the payment provider returns to the course being bought.
  const reopened = navigation?.type === "reload" || (navigation?.type === "back_forward" && !pathname.startsWith("/marketplace/"));
  if (reopened && !KEEP_ON_RELOAD.test(pathname)) window.history.replaceState(null, "", "/");
}

/**
 * Asks for what every page shows (account, dashboard, badges) right away, while the texts of the
 * interface are still arriving, instead of one after the other. Failures are the pages' to show.
 */
export function preloadAccount(queryClient: QueryClient): void {
  if (!tokenStore.get()) return;
  void queryClient.prefetchQuery({ queryKey: meKey, queryFn: auth.me });
  if (/^\/(study|offline)\//.test(window.location.pathname)) return;
  void queryClient.prefetchQuery({ queryKey: dashboardKey, queryFn: dashboard.get });
  void queryClient.prefetchQuery({ queryKey: inboxKey, queryFn: notifications.inbox });
}

const LAST_RECOVERY = "learnable.reloadedForUpdate";
const STAY = "learnable.stayOnPage";

/** Loads the app again on the page that is open, instead of starting from the dashboard. */
export function reloadHere(): void {
  try {
    sessionStorage.setItem(STAY, "1");
  } catch {
    // Without storage the reload starts from the dashboard.
  }
  window.location.reload();
}

function cameFromRecovery(): boolean {
  try {
    const stay = sessionStorage.getItem(STAY) !== null;
    sessionStorage.removeItem(STAY);
    return stay;
  } catch {
    return false;
  }
}

let preloading = 0;

/** Runs a fetch made ahead of need: if it fails nobody is waiting for it, so nothing happens. */
export async function quietly(load: () => Promise<unknown>): Promise<void> {
  preloading += 1;
  try {
    await load();
  } catch {
    // Fetched again when the page is opened.
  } finally {
    preloading -= 1;
  }
}

/** Whether the app may load itself again for an update: at most once a minute, so a version that
 * can't be loaded doesn't reload forever. */
export function mayReloadForUpdate(): boolean {
  try {
    return Date.now() - Number(sessionStorage.getItem(LAST_RECOVERY)) >= 60_000;
  } catch {
    return false; // Without storage there is no way to tell a loop.
  }
}

export function reloadForUpdate(): void {
  try {
    sessionStorage.setItem(LAST_RECOVERY, String(Date.now()));
  } catch {
    return;
  }
  reloadHere();
}

/** A page opened before an update asks for files that no longer exist: load the new version. */
export function reloadAfterUpdate(): void {
  window.addEventListener("vite:preloadError", () => {
    if (preloading === 0 && navigator.onLine && mayReloadForUpdate()) reloadForUpdate();
  });
}
