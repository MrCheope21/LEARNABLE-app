import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { failWith, mockApi, ok } from "../test/mockApi";
import { SESSION_EXPIRED_EVENT } from "./client";
import { courses } from "./endpoints";
import { renewSignIn, tokenStore } from "./token";

const MINUTE = 60_000;
const start = new Date("2026-12-30T10:00:00Z").getTime();
/** A one-hour token as the server makes them (the signature is the server's business). */
const token = (issuedAt: number, name = "a") => {
  const part = (value: unknown) => btoa(JSON.stringify(value)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
  return `${part({ alg: "HS256" })}.${part({ sub: "ü?>".length, iat: issuedAt / 1000, exp: issuedAt / 1000 + 3600 })}.${name}`;
};
const renewals = (requests: { path: string }[]) => requests.filter((r) => r.path.endsWith("/auth/refresh")).length;

describe("renewing the sign-in", () => {
  beforeEach(() => vi.useFakeTimers({ now: start, toFake: ["Date"] }));
  afterEach(() => vi.useRealTimers());

  it("asks for a new token once the old one is past half its life, and uses it from then on", async () => {
    const fresh = token(start + 31 * MINUTE, "b");
    const { requests } = mockApi([
      ["GET", /\/courses$/, ok([])],
      ["POST", /\/auth\/refresh$/, ok({ access_token: fresh, token_type: "bearer" })],
    ]);
    tokenStore.set(token(start));
    await courses.list();
    await renewSignIn();
    expect(renewals(requests)).toBe(0); // still young

    vi.setSystemTime(start + 31 * MINUTE);
    await courses.list();
    await renewSignIn(); // joins the renewal the request started
    expect(renewals(requests)).toBe(1);
    expect(tokenStore.get()).toBe(fresh);
    await courses.list();
    expect(requests.at(-1)?.headers.get("Authorization")).toBe(`Bearer ${fresh}`);
    expect(renewals(requests)).toBe(1);
  });

  it("goes by the time passed on this device, whose clock may be wrong", async () => {
    const { requests } = mockApi([["POST", /\/auth\/refresh$/, ok({ access_token: "x.y.z" })]]);
    tokenStore.set(token(start - 5 * 60 * MINUTE)); // this device is five hours ahead
    await renewSignIn();
    expect(renewals(requests)).toBe(0);
    vi.setSystemTime(start + 31 * MINUTE);
    await renewSignIn();
    expect(renewals(requests)).toBe(1);
  });

  it("doesn't sign back in whoever signed out while the answer was on its way", async () => {
    mockApi([["POST", /\/auth\/refresh$/, () => {
      tokenStore.clear();
      return { body: { access_token: token(start, "late") } };
    }]]);
    tokenStore.set(token(start));
    vi.setSystemTime(start + 31 * MINUTE);
    await renewSignIn();
    expect(tokenStore.get()).toBeNull();
  });

  it("never signs anybody out when it fails, and doesn't insist", async () => {
    const { requests } = mockApi([["POST", /\/auth\/refresh$/, failWith(401, "authentication_failed")]]);
    const expired = vi.fn();
    window.addEventListener(SESSION_EXPIRED_EVENT, expired);
    const old = token(start);
    tokenStore.set(old);
    vi.setSystemTime(start + 31 * MINUTE);
    await renewSignIn();
    await renewSignIn();
    expect(renewals(requests)).toBe(1);
    expect(tokenStore.get()).toBe(old);
    expect(expired).not.toHaveBeenCalled();
    window.removeEventListener(SESSION_EXPIRED_EVENT, expired);
  });
});
