/** Unset means "same origin" (the dev server proxies /api to the backend). */
export const API_BASE_URL = import.meta.env.LEARNABLE_PUBLIC_API_BASE_URL || window.location.origin;

const TOKEN_KEY = "learnable.accessToken";
/** When this device received the token (its own clock, which may be wrong, against itself). */
const RECEIVED_KEY = "learnable.accessTokenAt";

/**
 * The backend access token. It lives in localStorage so a reload keeps you signed in; it grants
 * access to this user's study data only, never to AI providers (those keys stay on the server).
 */
export const tokenStore = {
  get(): string | null {
    try {
      return localStorage.getItem(TOKEN_KEY);
    } catch {
      return null;
    }
  },
  set(token: string): void {
    localStorage.setItem(TOKEN_KEY, token);
    localStorage.setItem(RECEIVED_KEY, String(Date.now()));
  },
  clear(): void {
    try {
      localStorage.removeItem(TOKEN_KEY);
      localStorage.removeItem(RECEIVED_KEY);
    } catch {
      // Storage unavailable: nothing to clear.
    }
  },
  /** Whose token it is: tells apart what each account keeps on this device. */
  userId(): string | null {
    const sub = claims(this.get()).sub;
    return typeof sub === "string" ? sub : null;
  },
};

/** What the token says about itself; the server is the one that checks it. */
function claims(token: string | null): { sub?: unknown; iat?: unknown; exp?: unknown } {
  try {
    const payload = (token ?? "").split(".")[1] ?? "";
    return JSON.parse(atob(payload.replace(/-/g, "+").replace(/_/g, "/"))) as Record<string, unknown>;
  } catch {
    return {};
  }
}

const RETRY_MS = 60_000;
let renewing: Promise<void> | null = null;
let failedAt = -Infinity;

/**
 * Exchanges the token for a new one once past half its life. Called while the app is in use
 * (requests, typing), so whoever is studying isn't signed out half-way; an app left alone still
 * signs out. A renewal that fails changes nothing: the old token goes on until it expires.
 */
export function renewSignIn(): Promise<void> {
  if (renewing) return renewing;
  const token = tokenStore.get();
  const { iat, exp } = claims(token);
  if (!token || typeof iat !== "number" || typeof exp !== "number") return Promise.resolve();
  const now = Date.now();
  const received = Number(localStorage.getItem(RECEIVED_KEY)) || iat * 1000;
  if (now - received < ((exp - iat) * 1000) / 2 || Math.abs(now - failedAt) < RETRY_MS) return Promise.resolve();
  renewing = exchange(token)
    .then((ok) => {
      failedAt = ok ? -Infinity : now;
    })
    .finally(() => {
      renewing = null;
    });
  return renewing;
}

async function exchange(token: string): Promise<boolean> {
  try {
    const response = await fetch(`${API_BASE_URL}/api/v1/auth/refresh`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}` },
    });
    if (!response.ok) return false;
    const { access_token: next } = (await response.json()) as { access_token?: unknown };
    // Signed out, or somebody else signed in, while the answer was on its way: theirs stays.
    if (typeof next === "string" && tokenStore.get() === token) tokenStore.set(next);
    return true;
  } catch {
    return false;
  }
}
