import { useEffect, useRef, useState, type ReactNode } from "react";
import { useLocation } from "react-router-dom";
import { mayReloadForUpdate, reloadForUpdate } from "./entry";

/**
 * Moving an open page to a newly published version. A page can run an older one: the service
 * worker opens the kept copy when the server is slow, and a tab can stay open for days. It asks
 * the service worker for the current version when it opens and when it is looked at again, and
 * loads it the next time another page is opened: never while something is being done on one.
 */
const CHECK_EVERY_MS = 10 * 60_000;

let updateReady = false;

/** The service worker fetches the server's page, keeps it, and says which files it names. */
function check(): void {
  const worker = navigator.serviceWorker?.controller;
  if (!worker || !navigator.onLine) return;
  const channel = new MessageChannel();
  channel.port1.onmessage = (event: MessageEvent<{ files: string[] }>) => {
    channel.port1.close();
    const running = new Set(
      [...document.querySelectorAll("script[src], link[href]")].map((node) => node.getAttribute("src") ?? node.getAttribute("href")),
    );
    updateReady = event.data.files.some((file) => !running.has(file));
  };
  worker.postMessage({ type: "renew-shell" }, [channel.port2]);
}

export function watchForUpdates(): () => void {
  updateReady = false;
  let last = Date.now();
  check();
  const onVisible = () => {
    if (document.visibilityState !== "visible" || Date.now() - last < CHECK_EVERY_MS) return;
    last = Date.now();
    check();
  };
  document.addEventListener("visibilitychange", onVisible);
  return () => document.removeEventListener("visibilitychange", onVisible);
}

/** Renders the page at the current address, or loads the app again there if it has been updated:
 * decided before the page starts, so nothing (a study session) is begun twice. */
export function UpdateGate({ children }: { children: (pathname: string) => ReactNode }) {
  const { pathname } = useLocation();
  const [shown, setShown] = useState(pathname);
  const [reloading, setReloading] = useState(false);
  if (shown !== pathname) {
    setShown(pathname);
    if (updateReady && navigator.onLine && mayReloadForUpdate()) setReloading(true);
  }
  const asked = useRef(false);
  useEffect(() => {
    if (!reloading || asked.current) return;
    asked.current = true;
    reloadForUpdate();
  }, [reloading]);
  return reloading ? <div className="state" role="status" aria-busy="true" /> : children(pathname);
}
