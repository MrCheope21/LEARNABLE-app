import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { failWith, mockApi, ok } from "../test/mockApi";
import { renderApp } from "../test/render";
import { startAtDashboard } from "./entry";

function openedBy(type: NavigationTimingType, path: string): string {
  window.history.replaceState(null, "", path);
  vi.spyOn(performance, "getEntriesByType").mockReturnValue([{ type } as PerformanceNavigationTiming]);
  startAtDashboard();
  return window.location.pathname;
}

afterEach(() => {
  vi.restoreAllMocks();
  window.history.replaceState(null, "", "/");
});

describe("opening the app", () => {
  it("starts from the dashboard on a reload, and follows a link opened on purpose", () => {
    expect(openedBy("reload", "/study/c1?intent=LEARN")).toBe("/");
    expect(openedBy("back_forward", "/courses/c1")).toBe("/");
    expect(openedBy("navigate", "/review")).toBe("/review");
    expect(openedBy("back_forward", "/marketplace/l1")).toBe("/marketplace/l1");
    openedBy("reload", "/?invite=CODE");
    expect(window.location.search).toBe("?invite=CODE");
    expect(openedBy("reload", "/reset-password")).toBe("/reset-password");
    expect(openedBy("reload", "/offline/c1")).toBe("/offline/c1");
  });

  it("signing in leads to the dashboard, not to the page that was asked for", async () => {
    const user = userEvent.setup();
    const { requests } = mockApi([
      ["POST", /\/auth\/login$/, ok({ access_token: "t", token_type: "bearer" })],
      ["GET", /\/auth\/me$/, ok({ id: "u1", email: "ada@example.com", timezone: "UTC", daily_goal: 20, language: "en", display_name: null })],
      ["GET", /\/dashboard$/, failWith(503, "internal_error")],
    ]);
    renderApp("/courses/c1/questions", { signedIn: false });
    await user.type(await screen.findByLabelText("Email or username"), "ada@example.com");
    await user.type(screen.getByLabelText("Password"), "a-long-password");
    await user.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("navigation", { name: "Main" })).toBeInTheDocument();
    expect(requests.some((r) => r.path.includes("/courses/c1"))).toBe(false);
  });
});
