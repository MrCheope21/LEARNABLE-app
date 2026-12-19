import { dashboardKey, meKey } from "../api/queryKeys";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Suspense, useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { auth, dashboard } from "../api/endpoints";
import { useAuth } from "../auth/AuthContext";
import { BrandLogo } from "../brand/BrandLogo";
import { Icon, type IconName } from "../components/Icon";
import { ErrorBanner } from "../components/QueryState";
import { badge, useInbox } from "../features/notifications/useInbox";
import { useI18n } from "../i18n";
import { useOffline } from "../pwa";
import * as offlineStore from "../features/offline/store";
import { ErrorBoundary } from "./ErrorBoundary";


/** Full-width blue navigation: logo (home), destinations, streak, XP and the account menu. */
export function AppShell() {
  const { pathname } = useLocation();
  return (
    <div className="shell">
      <TopNav />
      <OfflineNotice />
      <div className="content">
        <ErrorBoundary resetKey={pathname}>
          <Suspense fallback={<div className="state" role="status" aria-busy="true" />}>
            <Outlet />
          </Suspense>
        </ErrorBoundary>
      </div>
      <BottomNav />
    </div>
  );
}

/**
 * Without a network the app still opens (service worker): the courses downloaded for offline
 * review are listed here. Back online, answers given offline are sent.
 */
function OfflineNotice() {
  const { t } = useI18n();
  const offline = useOffline();
  const [downloaded, setDownloaded] = useState(() => Object.values(offlineStore.packs()));
  useEffect(() => offlineStore.subscribe(() => setDownloaded(Object.values(offlineStore.packs()))), []);
  useEffect(() => {
    if (!offline && offlineStore.queue().length > 0) void offlineStore.sync();
  }, [offline]);
  if (!offline) return null;
  return (
    <div className="offline-notice" role="status">
      <span>{downloaded.length > 0 ? t("offline.noticeWithCourses") : t("offline.notice")}</span>
      {downloaded.map((pack) => (
        <Link key={pack.course_id} to={`/offline/${pack.course_id}`}>
          {pack.title}
        </Link>
      ))}
    </div>
  );
}

const BOTTOM_ITEMS: { to: string; icon: IconName; label: "nav.courses" | "nav.review" | "nav.progress" | "nav.community" | "nav.marketplace" }[] = [
  { to: "/courses", icon: "courses", label: "nav.courses" },
  { to: "/review", icon: "review", label: "nav.review" },
  { to: "/progress", icon: "progress", label: "nav.progress" },
  { to: "/community", icon: "community", label: "nav.community" },
  { to: "/marketplace", icon: "store", label: "nav.marketplace" },
];

/** Phones: the five main destinations as a fixed bar at the thumb, instead of a cramped top row. */
function BottomNav() {
  const { t } = useI18n();
  const inbox = useInbox();
  const social = inbox.messages + inbox.friend_requests;
  return (
    <nav className="bottom-nav" aria-label={t("nav.mobile")}>
      {BOTTOM_ITEMS.map((item) => (
        <NavLink key={item.to} to={item.to}>
          <span className="bottom-icon">
            <Icon name={item.icon} size={22} />
            {item.to === "/community" && social > 0 && (
              <span className="count-badge" role="img" aria-label={t("nav.socialBadge", { n: social })}>
                {badge(social)}
              </span>
            )}
          </span>
          <span>{t(item.label)}</span>
        </NavLink>
      ))}
    </nav>
  );
}

export function TopNav() {
  const summary = useQuery({ queryKey: dashboardKey, queryFn: dashboard.get });
  const streak = summary.data?.streak.current;
  const xp = summary.data?.xp.today;
  const { t } = useI18n();
  const inbox = useInbox();
  const social = inbox.messages + inbox.friend_requests;
  return (
    <header className="topnav">
      <div className="topnav-inner">
        <Link to="/" className="home-link" aria-label={t("nav.home")}>
          <BrandLogo tone="white" height={26} />
        </Link>
        <nav className="nav-links" aria-label={t("nav.main")}>
          <NavLink to="/courses">{t("nav.courses")}</NavLink>
          <NavLink to="/review">{t("nav.review")}</NavLink>
          <NavLink to="/progress">{t("nav.progress")}</NavLink>
          <NavLink to="/community">
            {t("nav.community")}
            {social > 0 && (
              <span className="count-badge" role="img" aria-label={t("nav.socialBadge", { n: social })}>
                {badge(social)}
              </span>
            )}
          </NavLink>
          <NavLink to="/marketplace">{t("nav.marketplace")}</NavLink>
          <NavLink to="/guide">{t("nav.guide")}</NavLink>
        </nav>
        <div className="nav-stats">
          {streak !== undefined && (
            <span className="nav-stat" title={t("nav.streak", { n: streak })} aria-label={t("nav.streak", { n: streak })}>
              <FlameIcon /> {streak}
            </span>
          )}
          {xp !== undefined && (
            <span className="nav-stat xp-stat" title={t("nav.xpToday", { n: xp })} aria-label={t("nav.xpToday", { n: xp })}>
              <XpIcon /> +{xp.toLocaleString()}
            </span>
          )}
          <NavLink to="/notifications" className="nav-bell" aria-label={inbox.notifications > 0 ? t("nav.notificationsN", { n: inbox.notifications }) : t("nav.notifications")}>
            <Icon name="bell" size={20} />
            {inbox.notifications > 0 && (
              <span className="count-badge" aria-hidden="true">
                {badge(inbox.notifications)}
              </span>
            )}
          </NavLink>
          <AccountMenu />
        </div>
      </div>
    </header>
  );
}

function AccountMenu() {
  const { signOut } = useAuth();
  const { t } = useI18n();
  const me = useQuery({ queryKey: meKey, queryFn: auth.me });
  const [open, setOpen] = useState(false);
  const menuId = useId();
  const container = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (event: MouseEvent | KeyboardEvent) => {
      if (event instanceof KeyboardEvent ? event.key === "Escape" : !container.current?.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", close);
    return () => {
      document.removeEventListener("mousedown", close);
      document.removeEventListener("keydown", close);
    };
  }, [open]);
  const name = me.data?.display_name || me.data?.email || "";
  return (
    <div className="account" ref={container}>
      <button
        type="button"
        className="account-button"
        aria-haspopup="true"
        aria-expanded={open}
        aria-controls={menuId}
        aria-label={t("account.menu")}
        onClick={() => setOpen((v) => !v)}
      >
        {name ? name[0]?.toUpperCase() : "·"}
      </button>
      {open && (
        <div className="account-menu" id={menuId}>
          {me.data?.display_name && <strong>{me.data.display_name}</strong>}
          <span className="email">{me.data?.email}</span>
          <Link to="/settings" className="button" onClick={() => setOpen(false)}>
            {t("account.settings")}
          </Link>
          <Link to="/guide" className="button" onClick={() => setOpen(false)}>
            {t("account.guide")}
          </Link>
          {me.data?.is_admin && (
            <Link to="/admin" className="button" onClick={() => setOpen(false)}>
              {t("account.admin")}
            </Link>
          )}
          <button type="button" onClick={signOut}>
            {t("account.signOut")}
          </button>
        </div>
      )}
    </div>
  );
}

function zones(current: string): string[] {
  let all: string[] = [];
  try {
    all = Intl.supportedValuesOf("timeZone");
  } catch {
    // An older browser: only the current zone (and UTC) can be offered.
  }
  return Array.from(new Set([...all, "UTC", current].filter(Boolean)));
}

/** "UTC+02:00" for a zone right now ("" if the browser doesn't know the zone). */
function offsetLabel(zone: string): string {
  try {
    const part = new Intl.DateTimeFormat("en", { timeZone: zone, timeZoneName: "longOffset" })
      .formatToParts(new Date())
      .find((p) => p.type === "timeZoneName")?.value;
    return part === "GMT" ? "UTC+00:00" : (part ?? "").replace("GMT", "UTC");
  } catch {
    return "";
  }
}

/** Zones grouped by region ("Europe", "America", ...), each as "Rome (UTC+02:00)". */
function groupedZones(current: string): [string, { zone: string; label: string }[]][] {
  const groups = new Map<string, { zone: string; label: string }[]>();
  for (const zone of zones(current)) {
    const [region, ...rest] = zone.split("/");
    const city = (rest.join(" / ") || region || zone).replace(/_/g, " ");
    const offset = offsetLabel(zone);
    const key = rest.length ? (region ?? "Other") : "Other";
    groups.set(key, [...(groups.get(key) ?? []), { zone, label: offset ? `${city} (${offset})` : city }]);
  }
  return [...groups.entries()].sort(([a], [b]) => a.localeCompare(b));
}

// One well-known city per offset people actually live in: enough for nearly everyone, instead
// of the browser's ~400 zones.
const COMMON_ZONES = [
  "Pacific/Honolulu",
  "America/Anchorage",
  "America/Los_Angeles",
  "America/Denver",
  "America/Chicago",
  "America/New_York",
  "America/Sao_Paulo",
  "Atlantic/Azores",
  "Europe/London",
  "Europe/Rome",
  "Europe/Athens",
  "Europe/Istanbul",
  "Asia/Dubai",
  "Asia/Karachi",
  "Asia/Kolkata",
  "Asia/Dhaka",
  "Asia/Bangkok",
  "Asia/Shanghai",
  "Asia/Tokyo",
  "Australia/Sydney",
  "Pacific/Auckland",
];

function deviceZone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || "";
  } catch {
    return "";
  }
}

function cityOf(zone: string): string {
  return (zone.split("/").slice(1).join(" / ") || zone).replace(/_/g, " ");
}

/**
 * The time zone that decides when the user's day starts. A short list (their zone, this
 * device's, one city per common offset); the full list of every zone only on request.
 */
export function TimezoneForm({ current }: { current: string }) {
  const queryClient = useQueryClient();
  const { t } = useI18n();
  const [value, setValue] = useState(current);
  const [all, setAll] = useState(false);
  const device = useMemo(() => deviceZone(), []);
  const groups = useMemo(() => (all ? groupedZones(current) : []), [all, current]);
  const short = useMemo(() => {
    const zones = Array.from(new Set([current, device, ...COMMON_ZONES].filter(Boolean)));
    return zones.map((zone) => ({ zone, label: `${cityOf(zone)}${offsetLabel(zone) ? ` (${offsetLabel(zone)})` : ""}` }));
  }, [current, device]);
  const save = useMutation({
    mutationFn: (timezone: string) => auth.updateMe({ timezone }),
    onSuccess: (user) => {
      queryClient.setQueryData(meKey, user);
      void queryClient.invalidateQueries({ queryKey: dashboardKey });
    },
  });
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (value && value !== current) save.mutate(value);
  };
  return (
    <form onSubmit={submit} className="timezone-form">
      <label>
        {t("settings.timezone")}
        <select value={value} onChange={(e) => setValue(e.target.value)}>
          {all
            ? groups.map(([region, list]) => (
                <optgroup key={region} label={region}>
                  {list.map(({ zone, label }) => (
                    <option key={zone} value={zone}>
                      {label}
                    </option>
                  ))}
                </optgroup>
              ))
            : short.map(({ zone, label }) => (
                <option key={zone} value={zone}>
                  {label}
                  {zone === device ? ` · ${t("settings.tzDevice")}` : ""}
                </option>
              ))}
        </select>
      </label>
      {device && device !== value && (
        <button type="button" className="link" onClick={() => setValue(device)}>
          {t("settings.tzUseDevice", { zone: cityOf(device) })}
        </button>
      )}
      {!all && (
        <button type="button" className="link" onClick={() => setAll(true)}>
          {t("settings.tzAll")}
        </button>
      )}
      <ErrorBanner error={save.error} />
      <button type="submit" disabled={save.isPending || !value || value === current}>
        {t("common.save")}
      </button>
    </form>
  );
}

/** An id usable inside url(#…): React's ids carry characters a url reference doesn't take. */
function useSvgId(prefix: string): string {
  return `${prefix}-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
}

/** The streak: a warm two-tone flame, a bright core inside an orange-red body. */
export function FlameIcon({ size = 18 }: { size?: number }) {
  const body = useSvgId("flame-body");
  const core = useSvgId("flame-core");
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" focusable="false" className="flame">
      <defs>
        <linearGradient id={body} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#ffb547" />
          <stop offset="0.55" stopColor="#ff7a1f" />
          <stop offset="1" stopColor="#e8401c" />
        </linearGradient>
        <linearGradient id={core} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#fff6c2" />
          <stop offset="1" stopColor="#ffc93a" />
        </linearGradient>
      </defs>
      <path
        fill={`url(#${body})`}
        d="M12 1.8c1.1 3.1-.3 4.9-1.8 6.5C8.6 10 6.8 11.9 6.8 15c0 3.7 2.5 6.9 6 6.9 3.6 0 6.2-3 6.2-6.8 0-2.8-1.3-4.8-2.7-6.2-.3 1.7-1.1 2.8-2.3 3.4.4-4.1-.5-7.6-2-10.5z"
      />
      <path
        fill={`url(#${core})`}
        d="M12.6 12.1c0 1.7-1.5 2.6-2 3.9-.6 1.6.4 3.9 2.3 3.9 1.9 0 2.9-1.5 2.7-3.2-.1-1.4-1-2.2-1.6-2.8-.2.8-.6 1.2-1.1 1.4.2-1.2.1-2.2-.3-3.2z"
      />
    </svg>
  );
}

/** XP: a gold five-point star with a soft highlight, distinct from the streak flame. */
export function XpIcon({ size = 18 }: { size?: number }) {
  const gold = useSvgId("xp-gold");
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" focusable="false" className="xp-symbol">
      <defs>
        <linearGradient id={gold} x1="0" y1="0" x2="1" y2="1">
          <stop offset="0" stopColor="#ffe27a" />
          <stop offset="0.6" stopColor="#ffc21f" />
          <stop offset="1" stopColor="#f29a00" />
        </linearGradient>
      </defs>
      <polygon
        points="12,2.4 14.9,8.3 21.4,9.2 16.7,13.8 17.8,20.3 12,17.2 6.2,20.3 7.3,13.8 2.6,9.2 9.1,8.3"
        fill={`url(#${gold})`}
        stroke="#c97c00"
        strokeWidth="1.1"
        strokeLinejoin="round"
      />
      <ellipse cx="10.4" cy="9.9" rx="1.6" ry="0.8" fill="#fff" opacity="0.55" transform="rotate(-35 10.4 9.9)" />
    </svg>
  );
}
