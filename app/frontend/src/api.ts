// API client + types for the 90+ public API (docs/backend-spec.md §6, §8, §15).
// Every §15 field is optional: the backend may not have it yet.

export type Score = { home: number; away: number };
export type Player = { number: number; name: string; pos: "GK" | "DF" | "MF" | "FW" | string };
export type Lineup = { formation?: string | null; players?: Player[] | null; bench?: Player[] | null };

export type Match = {
  id: number;
  slug: string;
  title: string;
  home_team: string;
  away_team: string;
  home_color: string;
  away_color: string;
  competition: string;
  duration_s: number;
  price_cents: number;
  home_short?: string | null;
  away_short?: string | null;
  venue?: string | null;
  attendance?: number | null;
  referee?: string | null;
  weather?: { temp_c?: number | null; condition?: string | null } | null;
  home_form?: string | null;
  away_form?: string | null;
  head_to_head?: { home_wins: number; draws: number; away_wins: number } | null;
  tagline?: string | null;
  lineups?: { home?: Lineup | null; away?: Lineup | null } | null;
};

export type Status = "scheduled" | "live" | "finished" | "interrupted";

export type Broadcast = {
  id: number;
  match: Match;
  price_cents: number;
  current_price_cents?: number | null;
  starts_at: string;
  ends_at: string;
  status: Status;
  has_ticket: boolean;
  live?: { minute: number; score: Score } | null;
  tickets_sold?: number | null;
};

export type Schedule = { now: string; live: Broadcast[]; upcoming: Broadcast[] };

export type Ticket = {
  id: number;
  broadcast_id: number;
  price_cents: number;
  created_at: string;
  refunded_at?: string | null;
  refund_cents?: number | null;
};

export type MatchEvent = {
  video_t: number;
  minute: number;
  type: string;
  team: "home" | "away" | null;
  player?: string | null;
  detail?: Record<string, unknown> | null;
  text?: string | null;
};

export type Pair = { home: number; away: number };

export type LiveStats = {
  broadcast_id: number;
  status: Status;
  elapsed_s: number;
  duration_s: number;
  minute: number;
  match: Partial<Match>;
  score: Score;
  stats: {
    possession?: Pair;
    shots?: Pair;
    shots_on_target?: Pair;
    corners?: Pair;
    fouls?: Pair;
    yellow?: Pair;
    red?: Pair;
  };
  events: MatchEvent[];
  momentum?: { from_minute: number; home: number; away: number }[] | null;
  last_goal?: MatchEvent | null;
};

export class ApiError extends Error {
  constructor(public status: number, public code: string) {
    super(code);
  }
}

const TOKEN_KEY = "ninetyplus.jwt";
export const auth = {
  get: () => localStorage.getItem(TOKEN_KEY),
  set: (t: string) => localStorage.setItem(TOKEN_KEY, t),
  clear: () => localStorage.removeItem(TOKEN_KEY),
};

async function req<T>(method: string, path: string, body?: unknown, withAuth = true): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const tok = auth.get();
  if (withAuth && tok) headers["Authorization"] = `Bearer ${tok}`;
  const r = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body) });
  const text = await r.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = null;
  }
  if (!r.ok) {
    const d = (data as { detail?: unknown } | null)?.detail;
    const code = typeof d === "string" ? d : Array.isArray(d) ? "invalid_input" : `http_${r.status}`;
    if (r.status === 401 && withAuth && tok && path !== "/api/auth/login") {
      auth.clear();
      window.dispatchEvent(new Event("np-auth"));
    }
    throw new ApiError(r.status, code);
  }
  return data as T;
}

export const api = {
  schedule: () => req<Schedule>("GET", "/api/schedule"),
  me: () => req<{ id: number; email: string; display_name: string }>("GET", "/api/me"),
  login: (email: string, password: string) =>
    req<{ access_token: string }>("POST", "/api/auth/login", { email, password }, false),
  register: (email: string, password: string, display_name: string) =>
    req<{ id: number }>("POST", "/api/auth/register", { email, password, display_name }, false),
  purchase: (id: number, card_number: string) =>
    req<Ticket>("POST", `/api/broadcasts/${id}/purchase`, { card_number }),
  tickets: () => req<{ ticket: Ticket; broadcast: Broadcast }[]>("GET", "/api/me/tickets"),
  watchToken: (id: number) => req<{ url: string; expires: number }>("POST", `/api/watch/${id}/token`),
  stats: (id: number) => req<LiveStats>("GET", `/stats/broadcasts/${id}`, undefined, false),
};

export const ERR_COPY: Record<string, string> = {
  email_taken: "That email already has an account. Log in instead.",
  invalid_credentials: "Wrong email or password.",
  already_owned: "You already have a ticket for this one.",
  broadcast_finished: "Too late, the final whistle has gone.",
  broadcast_interrupted: "This broadcast was cut. Tickets were refunded.",
  no_ticket: "You need a ticket first.",
  not_started: "Not kicked off yet.",
  invalid_input: "Check the form: something doesn't look right.",
};
export const errText = (e: unknown) =>
  e instanceof ApiError ? ERR_COPY[e.code] ?? `Something went wrong (${e.code}).` : "Network trouble. Try again.";
