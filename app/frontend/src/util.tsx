import { useEffect, useRef, useState } from "react";
import type { Broadcast, Match } from "./api";

export const money = (c: number | null | undefined) => (c == null ? "–" : `$${(c / 100).toFixed(2)}`);

export const short = (m: Partial<Match>, side: "home" | "away") => {
  const s = side === "home" ? m.home_short : m.away_short;
  if (s) return s;
  const name = (side === "home" ? m.home_team : m.away_team) ?? "???";
  return name.replace(/[^A-Za-z]/g, "").slice(0, 3).toUpperCase() || "???";
};

export const priceNow = (b: Broadcast) =>
  b.current_price_cents != null ? b.current_price_cents : b.status === "scheduled" || b.status === "live" ? b.price_cents : null;

export const discountPct = (b: Broadcast) => {
  const p = priceNow(b);
  if (p == null || p >= b.price_cents) return 0;
  return Math.round((1 - p / b.price_cents) * 100);
};

export const hhmm = (iso: string) => {
  const d = new Date(iso);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};

export const mmss = (sec: number) => {
  const s = Math.max(0, Math.floor(sec));
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = s % 60;
  const mm = `${String(m).padStart(2, "0")}:${String(r).padStart(2, "0")}`;
  return h ? `${h}:${mm}` : mm;
};

/** Local "now" corrected by the server clock offset (from /api/schedule `now`). */
let clockOffset = 0;
export const setServerNow = (iso: string) => {
  const t = Date.parse(iso);
  if (!Number.isNaN(t)) clockOffset = t - Date.now();
};
export const serverNow = () => Date.now() + clockOffset;

export function useTick(ms = 1000) {
  const [, set] = useState(0);
  useEffect(() => {
    const t = setInterval(() => set((x) => x + 1), ms);
    return () => clearInterval(t);
  }, [ms]);
}

export function usePoll<T>(fn: () => Promise<T>, ms: number, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<unknown>(null);
  const fnRef = useRef(fn);
  fnRef.current = fn;
  const [n, setN] = useState(0);
  useEffect(() => {
    let alive = true;
    const run = () =>
      fnRef
        .current()
        .then((d) => alive && (setData(d), setError(null)))
        .catch((e) => alive && setError(e));
    run();
    const t = setInterval(run, ms);
    return () => {
      alive = false;
      clearInterval(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ms, n, ...deps]);
  return { data, error, refresh: () => setN((x) => x + 1) };
}

/** Team colour chip: the team colour with a darker/lighter second half. */
export function Chip({ color, className = "", style }: { color?: string; className?: string; style?: React.CSSProperties }) {
  const c = color || "#777";
  return (
    <span
      className={`chip ${className}`}
      style={{ ["--a" as string]: c, ["--b" as string]: shade(c), ...style } as React.CSSProperties}
    />
  );
}

function shade(hex: string) {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex);
  if (!m) return "#111";
  const n = parseInt(m[1], 16);
  const r = n >> 16,
    g = (n >> 8) & 255,
    b = n & 255;
  const lum = 0.299 * r + 0.587 * g + 0.114 * b;
  return lum > 140 ? "#151515" : "#f3efe6";
}

export function Form({ form }: { form?: string | null }) {
  if (!form) return null;
  return (
    <span className="form">
      {form
        .slice(0, 5)
        .split("")
        .map((c, i) => (
          <i key={i} className={`f${c}`}>
            {c}
          </i>
        ))}
    </span>
  );
}

export function Spark({ points, className = "" }: { points: number[]; className?: string }) {
  if (points.length < 2) points = [0, 0];
  const max = Math.max(1, ...points);
  const pts = points.map((p, i) => `${(i / (points.length - 1)) * 120},${26 - (p / max) * 22}`).join(" ");
  return (
    <svg className={`spark ${className}`} viewBox="0 0 120 28" preserveAspectRatio="none">
      <polyline points={pts} />
    </svg>
  );
}

export const matchMeta = (m: Partial<Match>) => {
  const parts: string[] = [];
  if (m.venue) parts.push(m.venue);
  if (m.attendance != null) parts.push(`${m.attendance.toLocaleString("en-US")} in`);
  if (m.weather && m.weather.temp_c != null)
    parts.push(`${m.weather.temp_c}°C${m.weather.condition ? ` ${m.weather.condition}` : ""}`);
  if (m.referee) parts.push(`Ref: ${m.referee}`);
  return parts;
};

export function navigate(path: string) {
  window.history.pushState({}, "", path);
  window.dispatchEvent(new PopStateEvent("popstate"));
  window.scrollTo(0, 0);
}
