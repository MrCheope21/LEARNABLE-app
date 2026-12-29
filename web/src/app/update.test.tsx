import { act, render, screen } from "@testing-library/react";
import { MemoryRouter, useNavigate } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import * as entry from "./entry";
import { UpdateGate, watchForUpdates } from "./update";

/** A service worker that answers with the files the server's current page names. */
function serverHas(files: string[]) {
  const postMessage = vi.fn((_message: unknown, ports: MessagePort[]) => ports[0]?.postMessage({ files }));
  Object.defineProperty(navigator, "serviceWorker", { configurable: true, value: { controller: { postMessage } } });
  return postMessage;
}

const opened = vi.fn();
function Study() {
  opened();
  return <p>studying</p>;
}
function Page() {
  const navigate = useNavigate();
  return <button onClick={() => void navigate("/study/c1")}>go</button>;
}
function show() {
  render(
    <MemoryRouter initialEntries={["/"]}>
      <UpdateGate>{(pathname) => (pathname === "/" ? <Page /> : <Study />)}</UpdateGate>
    </MemoryRouter>,
  );
}
const answered = () => act(() => new Promise((resolve) => setTimeout(resolve, 50)));

describe("a page that runs an older version", () => {
  let stop = () => {};
  const reload = vi.spyOn(entry, "reloadForUpdate");
  beforeEach(() => {
    reload.mockReset().mockImplementation(() => {});
    opened.mockReset();
    sessionStorage.clear();
    document.head.innerHTML = '<script type="module" src="/assets/index-old.js"></script>';
  });
  afterEach(() => {
    stop();
    document.head.innerHTML = "";
    Reflect.deleteProperty(navigator, "serviceWorker");
  });

  it("loads the new one when another page is opened, before that page starts", async () => {
    serverHas(["/assets/index-new.js"]);
    stop = watchForUpdates();
    show();
    await answered();
    expect(reload).not.toHaveBeenCalled(); // never under the user's hands
    act(() => screen.getByRole("button").click());
    expect(reload).toHaveBeenCalledTimes(1);
    expect(opened).not.toHaveBeenCalled();
  });

  it("does nothing when it is already the current one", async () => {
    serverHas(["/assets/index-old.js"]);
    stop = watchForUpdates();
    show();
    await answered();
    act(() => screen.getByRole("button").click());
    expect(reload).not.toHaveBeenCalled();
    expect(screen.getByText("studying")).toBeInTheDocument();
  });

  it("does not reload again and again if the new version can't be loaded", async () => {
    serverHas(["/assets/index-new.js"]);
    sessionStorage.setItem("learnable.reloadedForUpdate", String(Date.now()));
    stop = watchForUpdates();
    show();
    await answered();
    act(() => screen.getByRole("button").click());
    expect(reload).not.toHaveBeenCalled();
    expect(screen.getByText("studying")).toBeInTheDocument();
  });
});
