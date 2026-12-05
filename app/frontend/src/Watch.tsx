import * as Collapsible from "@radix-ui/react-collapsible";
import * as Tabs from "@radix-ui/react-tabs";
import { AnimatePresence, motion } from "framer-motion";
import Hls from "hls.js";
import { useEffect, useMemo, useRef, useState } from "react";
import { useApp } from "./App";
import { ApiError, api, errText, type Broadcast, type LiveStats, type Lineup, type MatchEvent, type Ticket } from "./api";
import { Chip, matchMeta, mmss, money, navigate, serverNow, short, Spark, useTick } from "./util";

type Phase =
  | { k: "loading" }
  | { k: "not_started" }
  | { k: "no_ticket" }
  | { k: "login" }
  | { k: "error"; msg: string }
  | { k: "playing"; url: string }
  | { k: "finished" }
  | { k: "interrupted" };

export default function Watch({ id }: { id: number }) {
  const { schedule, user, askLogin, buy, purchases, refreshSchedule } = useApp();
  const [phase, setPhase] = useState<Phase>({ k: "loading" });
  const [mine, setMine] = useState<{ ticket: Ticket; broadcast: Broadcast } | null>(null);
  const [stats, setStats] = useState<LiveStats | null>(null);
  const [open, setOpen] = useState(false);
  const [toast, setToast] = useState<MatchEvent | null>(null);
  const lastGoalKey = useRef<string | null | undefined>(undefined);
  const [tokenTry, setTokenTry] = useState(0);

  const fromSched = schedule ? [...schedule.live, ...schedule.upcoming].find((b) => b.id === id) ?? null : null;
  const b: Broadcast | null = fromSched ?? mine?.broadcast ?? null;

  // a brand-new broadcast may not be in the last schedule poll yet: refresh once so the gate can offer a ticket
  const known = !!fromSched;
  useEffect(() => {
    if (!known && schedule) refreshSchedule();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [id, known, phase.k]);

  // my ticket (price for refund line, starts_at for countdown)
  useEffect(() => {
    if (!user) return;
    api
      .tickets()
      .then((ts) => setMine(ts.find((t) => t.broadcast.id === id || t.ticket.broadcast_id === id) ?? null))
      .catch(() => {});
  }, [user, id, phase.k, purchases]);

  // watch token
  useEffect(() => {
    let alive = true;
    api
      .watchToken(id)
      .then((t) => alive && setPhase({ k: "playing", url: t.url }))
      .catch((e) => {
        if (!alive) return;
        if (e instanceof ApiError) {
          if (e.status === 401) return setPhase({ k: "login" });
          if (e.code === "not_started") return setPhase({ k: "not_started" });
          if (e.code === "no_ticket") return setPhase({ k: "no_ticket" });
          if (e.code === "broadcast_finished") return setPhase({ k: "finished" });
          if (e.code === "broadcast_interrupted") return setPhase({ k: "interrupted" });
        }
        setPhase({ k: "error", msg: errText(e) });
      });
    return () => {
      alive = false;
    };
  }, [id, tokenTry, user?.id, purchases]);

  // live-stats poll
  useEffect(() => {
    let alive = true;
    const run = () =>
      api
        .stats(id)
        .then((s) => {
          if (!alive) return;
          setStats(s);
          const g = s.last_goal ?? null;
          const key = g ? `${g.video_t}-${g.team}-${g.minute}` : null;
          if (lastGoalKey.current !== undefined && key && key !== lastGoalKey.current) {
            setToast(g);
            setTimeout(() => setToast(null), 5000);
          }
          lastGoalKey.current = key;
          if (s.status === "interrupted") setPhase({ k: "interrupted" });
          else if (s.status === "finished") setPhase((p) => (p.k === "playing" || p.k === "loading" ? { k: "finished" } : p));
        })
        .catch(() => {});
    run();
    const t = setInterval(run, 3000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [id]);

  const m = { ...(stats?.match ?? {}), ...(b?.match ?? {}) };
  const score = stats?.score ?? b?.live?.score ?? { home: 0, away: 0 };
  const minute = stats?.minute ?? b?.live?.minute ?? 0;

  if (phase.k === "finished") return <MatchEnded stats={stats} b={b} mine={mine} />;
  if (phase.k === "interrupted") return <BroadcastEnded stats={stats} b={b} mine={mine} />;

  const meta = matchMeta(m);
  return (
    <main className={`watch ${open ? "expanded" : ""}`}>
      <Collapsible.Root open={open} onOpenChange={setOpen} className="wrow">
        <div className="stage">
          <div className="video">
            {phase.k === "playing" ? (
              <Player
                key={tokenTry}
                url={phase.url}
                onEnd={() => setPhase({ k: "finished" })}
                onFatal={() => setTokenTry((x) => x + 1)}
              />
            ) : (
              <Gate phase={phase} b={b} onRetry={() => setTokenTry((x) => x + 1)} askLogin={askLogin} buy={buy} />
            )}
            <div className="scorebar">
              <Chip color={m.home_color} />
              <b>{short(m, "home")}</b>
              <span className="s">
                {score.home} – {score.away}
              </span>
              <b>{short(m, "away")}</b>
              <Chip color={m.away_color} />
              <span className="m">
                <span className="pulse" />
                {minute}'
              </span>
              <Spark className="mom" points={momentumSeries(stats).map((x) => x.home + x.away)} />
              <Collapsible.Trigger className="stbtn">{open ? "Hide the numbers ▸" : "◂ Numbers"}</Collapsible.Trigger>
            </div>
            <AnimatePresence>
              {toast && (
                <motion.div
                  className="toast"
                  initial={{ opacity: 0, y: -40, scale: 0.8 }}
                  animate={{ opacity: 1, y: 0, scale: 1 }}
                  exit={{ opacity: 0, y: -20 }}
                  transition={{ type: "spring", stiffness: 400, damping: 18 }}
                >
                  <span className="ball">⚽</span>
                  <div>
                    <b>GOOOAL</b>
                    <span>
                      {toast.player ?? (toast.team === "home" ? m.home_team : m.away_team)} · {toast.minute}'
                    </span>
                  </div>
                  <span className="tsc">
                    {score.home} – {score.away}
                  </span>
                </motion.div>
              )}
            </AnimatePresence>
            <span className="bug">
              90<i>+</i> LIVE
            </span>
          </div>
          <div className="below">
            <h1>
              {m.home_team ?? "…"} <span>v</span> {m.away_team ?? ""}
            </h1>
            <p>
              {[...meta, mine ? `your ticket #90-${mine.ticket.id}, ${money(mine.ticket.price_cents)}` : null]
                .filter(Boolean)
                .join(" · ") || m.competition}
            </p>
          </div>
        </div>
        <AnimatePresence initial={false}>
          {open && (
            <Collapsible.Content forceMount asChild>
              <motion.aside
                className="panel"
                initial={{ width: 0, opacity: 0 }}
                animate={{ width: 400, opacity: 1 }}
                exit={{ width: 0, opacity: 0 }}
                transition={{ duration: 0.25 }}
              >
                <StatsPanel stats={stats} m={m} onClose={() => setOpen(false)} />
              </motion.aside>
            </Collapsible.Content>
          )}
        </AnimatePresence>
      </Collapsible.Root>
    </main>
  );
}

function Player({ url, onEnd, onFatal }: { url: string; onEnd: () => void; onFatal: () => void }) {
  const ref = useRef<HTMLVideoElement>(null);
  const [muted, setMuted] = useState(true);
  const [paused, setPaused] = useState(false);
  const [waiting, setWaiting] = useState(true);
  useEffect(() => {
    const v = ref.current!;
    let hls: Hls | null = null;
    let dead = false;
    let retryT: ReturnType<typeof setTimeout> | undefined;
    let delay = 1000;
    const onEnded = () => onEnd();
    const onPlaying = () => setWaiting(false);
    v.addEventListener("ended", onEnded);
    v.addEventListener("playing", onPlaying);
    // The origin writes the first playlist ~1-2 s after kick-off, so a 404 on the manifest is normal:
    // keep retrying with a fresh Hls instance (1 s backoff, capped at 5 s) until it appears.
    // The parent unmounts us when the status becomes finished/interrupted; 403 goes back for a new token.
    const retry = () => {
      if (dead) return;
      setWaiting(true);
      clearTimeout(retryT);
      retryT = setTimeout(start, delay);
      delay = Math.min(5000, delay * 1.5);
    };
    const start = () => {
      if (dead) return;
      hls?.destroy();
      if (Hls.isSupported()) {
        const h = new Hls({ liveSyncDurationCount: 2, startPosition: -1, lowLatencyMode: false, manifestLoadingMaxRetry: 0 });
        hls = h;
        h.loadSource(url);
        h.attachMedia(v);
        h.on(Hls.Events.MANIFEST_PARSED, () => {
          delay = 1000;
          v.play().catch(() => {});
        });
        h.on(Hls.Events.FRAG_BUFFERED, () => setWaiting(false));
        h.on(Hls.Events.ERROR, (_e, data) => {
          if (!data.fatal || h !== hls) return;
          const code = data.response?.code;
          if (code === 403 || code === 410) return onFatal();
          if (data.type === Hls.ErrorTypes.MEDIA_ERROR) return h.recoverMediaError();
          retry();
        });
      } else if (v.canPlayType("application/vnd.apple.mpegurl")) {
        v.src = url;
        v.addEventListener("loadedmetadata", () => v.play().catch(() => {}), { once: true });
        v.addEventListener("error", retry, { once: true });
      }
    };
    start();
    return () => {
      dead = true;
      clearTimeout(retryT);
      v.removeEventListener("ended", onEnded);
      v.removeEventListener("playing", onPlaying);
      hls?.destroy();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [url]);
  return (
    <>
      <video ref={ref} className="vid" muted={muted} playsInline autoPlay onPause={() => setPaused(true)} onPlay={() => setPaused(false)} />
      {waiting && (
        <div className="feedwait">
          <span className="pulse" /> Waiting for kick-off feed…
        </div>
      )}
      <div className="controls">
        <button
          className="play"
          onClick={() => {
            const v = ref.current!;
            if (v.paused) v.play().catch(() => {});
            else v.pause();
          }}
        >
          {paused ? "▶" : "❚❚"}
        </button>
        <span className="lv">
          <span className="pulse" />
          LIVE
        </span>
        <div className="scrub">
          <span className="fill" />
        </div>
        <button className="vol" onClick={() => setMuted((x) => !x)}>
          {muted ? "🔇 unmute" : "🔊"}
        </button>
        <span className="vol">480p</span>
      </div>
    </>
  );
}

function Gate({
  phase,
  b,
  onRetry,
  askLogin,
  buy,
}: {
  phase: Phase;
  b: Broadcast | null;
  onRetry: () => void;
  askLogin: (then?: () => void) => void;
  buy: (b: Broadcast) => void;
}) {
  useTick(1000);
  const left = b ? (Date.parse(b.starts_at) - serverNow()) / 1000 : null;
  useEffect(() => {
    if (phase.k === "not_started" && left != null && left <= 25) onRetry();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [phase.k, left != null && left <= 25 ? Math.floor(left / 3) : 0]);
  return (
    <div className="gate pitch">
      <div className="plane">
        <div className="lines">
          <span className="half" />
          <span className="circle" />
          <span className="boxl" />
          <span className="boxr" />
        </div>
      </div>
      <div className="vignette" />
      <div className="gatebox">
        {phase.k === "loading" && <b>Finding your seat…</b>}
        {phase.k === "not_started" && (
          <>
            <small>Kick-off in</small>
            <b className="gcount">{left != null ? mmss(left) : "soon"}</b>
            <small>Stay here, the stream starts on its own.</small>
          </>
        )}
        {phase.k === "login" && (
          <>
            <b>Log in to watch</b>
            <button className="btn primary" onClick={() => askLogin(onRetry)}>
              Log in
            </button>
          </>
        )}
        {phase.k === "no_ticket" && (
          <>
            <b>No stub, no seat.</b>
            {b && (
              <button className="btn primary" onClick={() => buy(b)}>
                Buy a ticket
              </button>
            )}
          </>
        )}
        {phase.k === "error" && (
          <>
            <b>{phase.msg}</b>
            <button className="btn primary" onClick={onRetry}>
              Try again
            </button>
          </>
        )}
      </div>
    </div>
  );
}

function momentumSeries(s: LiveStats | null) {
  if (!s) return [];
  if (s.momentum && s.momentum.length) return s.momentum;
  // fallback: compute from events (spec §15.3 weights)
  const w: Record<string, number> = { goal: 3, shot_on_target: 2, shot: 1, corner: 1 };
  const n = Math.max(1, Math.floor(s.minute / 5) + 1);
  const out = Array.from({ length: n }, (_, i) => ({ from_minute: i * 5, home: 0, away: 0 }));
  for (const e of s.events) {
    const wt = w[e.type];
    if (!wt || !e.team) continue;
    const i = Math.min(n - 1, Math.floor(e.minute / 5));
    out[i][e.team] += wt;
  }
  return out;
}

function StatsPanel({ stats, m, onClose }: { stats: LiveStats | null; m: Record<string, unknown> & Partial<Broadcast["match"]>; onClose: () => void }) {
  const st = stats?.stats ?? {};
  const poss = st.possession ?? { home: 50, away: 50 };
  const mom = momentumSeries(stats);
  const maxMom = Math.max(1, ...mom.map((x) => Math.abs(x.home - x.away)));
  const rows: [string, { home: number; away: number } | undefined][] = [
    ["Shots", st.shots],
    ["On target", st.shots_on_target],
    ["Corners", st.corners],
    ["Fouls", st.fouls],
    ["Yellow cards", st.yellow],
    ["Red cards", st.red],
  ];
  const comm = useMemo(() => [...(stats?.events ?? [])].reverse(), [stats]);
  return (
    <div className="pinner">
      <div className="phead">
        <span>The numbers</span>
        <button className="x" onClick={onClose} aria-label="Close panel">
          ×
        </button>
      </div>
      <Tabs.Root defaultValue="stats" className="ptabs">
        <Tabs.List className="tabs">
          <Tabs.Trigger value="stats">Stats</Tabs.Trigger>
          <Tabs.Trigger value="lineups">Lineups</Tabs.Trigger>
          <Tabs.Trigger value="comm">Commentary</Tabs.Trigger>
        </Tabs.List>
        <Tabs.Content value="stats" className="tabc">
          <div className="poss">
            <div className="plabel">
              <span>{poss.home}%</span>
              <em>Possession</em>
              <span>{poss.away}%</span>
            </div>
            <div className="pbar">
              <span style={{ width: `${poss.home}%` }} />
              <span style={{ width: `${poss.away}%` }} />
            </div>
          </div>
          <h4>Momentum</h4>
          <div className="mom2">
            <div className="mbars">
              {mom.map((x, i) => {
                const d = x.home - x.away;
                const h = Math.max(3, (Math.abs(d) / maxMom) * 30);
                return <i key={i} className={d >= 0 ? "h" : "a"} style={{ height: d === 0 ? 2 : h }} title={`${x.from_minute}'`} />;
              })}
            </div>
            <div className="mlab">
              <span>0'</span>
              <span>HT</span>
              <span>{stats?.minute ?? 0}'</span>
            </div>
          </div>
          <div className="stats">
            {rows.map(([label, v]) => {
              const h = v?.home ?? 0,
                a = v?.away ?? 0,
                t = Math.max(1, h + a);
              return (
                <div className="srow" key={label}>
                  <b>{h}</b>
                  <div className="dual">
                    <span style={{ width: `${(h / t) * 100}%` }} />
                    <span style={{ width: `${(a / t) * 100}%` }} />
                  </div>
                  <b>{a}</b>
                  <em>{label}</em>
                </div>
              );
            })}
          </div>
        </Tabs.Content>
        <Tabs.Content value="lineups" className="tabc">
          {m.lineups && (m.lineups.home || m.lineups.away) ? (
            <div className="lu">
              <div className="lup">
                <Dots lineup={m.lineups.home} side="home" />
                <Dots lineup={m.lineups.away} side="away" />
                <span className="lmid" />
              </div>
              <div className="lcap">
                <b>
                  {short(m, "home")} {m.lineups.home?.formation ?? ""}
                </b>
                <b>
                  {short(m, "away")} {m.lineups.away?.formation ?? ""}
                </b>
              </div>
            </div>
          ) : (
            <p className="muted">Team sheets haven't reached the press box yet.</p>
          )}
          {m.lineups && (
            <div className="sheets">
              {(["home", "away"] as const).map((s) => (
                <ol key={s}>
                  <li className="sh">{s === "home" ? m.home_team : m.away_team}</li>
                  {(m.lineups?.[s]?.players ?? []).map((p) => (
                    <li key={p.number + p.name}>
                      <b>{p.number}</b> {p.name} <em>{p.pos}</em>
                    </li>
                  ))}
                </ol>
              ))}
            </div>
          )}
        </Tabs.Content>
        <Tabs.Content value="comm" className="tabc">
          <ol className="comm">
            {comm.length === 0 && <li>Nothing yet. Both sides still finding their boots.</li>}
            {comm.map((e, i) => (
              <li key={i}>
                <b>{e.minute}'</b>
                <span>{e.text || evLine(e, m)}</span>
              </li>
            ))}
          </ol>
        </Tabs.Content>
      </Tabs.Root>
    </div>
  );
}

function evLine(e: MatchEvent, m: Partial<Broadcast["match"]>) {
  const team = e.team === "home" ? m.home_team : e.team === "away" ? m.away_team : "";
  const who = e.player ? `${e.player} (${team})` : team;
  const map: Record<string, string> = {
    kickoff: "And we're off.",
    goal: `GOAL. ${who}.`,
    shot: `${who} lets fly. Not close enough.`,
    shot_on_target: `${who} forces a save.`,
    corner: `Corner to ${team}.`,
    foul: `Foul by ${who}.`,
    yellow: `Yellow card: ${who}.`,
    red: `RED CARD. ${who} is off.`,
    sub: `Substitution, ${team}${e.player ? `: ${e.player}` : ""}.`,
    half_time: "Half-time. Oranges all round.",
    full_time: "Full time.",
  };
  return map[e.type] ?? e.type;
}

function Dots({ lineup, side }: { lineup?: Lineup | null; side: "home" | "away" }) {
  const players = lineup?.players ?? [];
  if (!players.length) return null;
  const order = { GK: 0, DF: 1, MF: 2, FW: 3 } as Record<string, number>;
  const sorted = [...players].sort((a, b) => (order[a.pos] ?? 2) - (order[b.pos] ?? 2));
  let rows: number[] = [];
  const f = (lineup?.formation ?? "").split("-").map(Number);
  if (f.length && f.every((x) => x > 0) && f.reduce((a, b) => a + b, 0) === sorted.length - 1) rows = [1, ...f];
  else {
    const g: Record<number, number> = {};
    sorted.forEach((p) => (g[order[p.pos] ?? 2] = (g[order[p.pos] ?? 2] ?? 0) + 1));
    rows = Object.keys(g)
      .sort()
      .map((k) => g[Number(k)]);
  }
  const dots: JSX.Element[] = [];
  let idx = 0;
  rows.forEach((n, r) => {
    const depth = 6 + (r / Math.max(1, rows.length - 1)) * 38; // % from own goal line
    for (let j = 0; j < n && idx < sorted.length; j++, idx++) {
      const p = sorted[idx];
      const x = ((j + 1) / (n + 1)) * 100;
      const y = side === "home" ? depth : 100 - depth;
      dots.push(
        <i key={`${side}${idx}`} className={side === "away" ? "aw" : ""} style={{ left: `${x}%`, top: `${y}%` }} title={p.name}>
          {p.number}
        </i>,
      );
    }
  });
  return <>{dots}</>;
}

function ticketStub(b: Broadcast | null, stats: LiveStats | null) {
  const m = { ...(stats?.match ?? {}), ...(b?.match ?? {}) };
  return `${short(m, "home")} v ${short(m, "away")}`;
}

function MatchEnded({ stats, b, mine }: { stats: LiveStats | null; b: Broadcast | null; mine: { ticket: Ticket } | null }) {
  const { schedule } = useApp();
  const [left, setLeft] = useState(8);
  useEffect(() => {
    const t = setInterval(() => setLeft((x) => x - 1), 1000);
    return () => clearInterval(t);
  }, []);
  useEffect(() => {
    if (left <= 0) navigate("/");
  }, [left]);
  const m = { ...(stats?.match ?? {}), ...(b?.match ?? {}) };
  const sc = stats?.score ?? b?.live?.score;
  const goals = (stats?.events ?? []).filter((e) => e.type === "goal");
  const side = (t: "home" | "away") =>
    goals
      .filter((g) => g.team === t)
      .map((g) => `${g.player ?? "?"} ${g.minute}'`)
      .join(" · ");
  const st = stats?.stats;
  const next = schedule?.upcoming[0] ?? schedule?.live.find((x) => x.id !== b?.id);
  return (
    <main className="ended">
      <motion.div className="endcard" initial={{ scale: 0.9, opacity: 0 }} animate={{ scale: 1, opacity: 1 }}>
        <span className="ftpill">FULL TIME · 90'</span>
        <h2>That's the whistle.</h2>
        <div className="final">
          <div className="ft">
            <Chip color={m.home_color} />
            <b>{m.home_team ?? "Home"}</b>
          </div>
          <div className="big">{sc ? `${sc.home} – ${sc.away}` : "FT"}</div>
          <div className="ft">
            <Chip color={m.away_color} />
            <b>{m.away_team ?? "Away"}</b>
          </div>
        </div>
        {goals.length > 0 && (
          <ul className="scorers">
            <li>{side("home")}</li>
            <li>{side("away")}</li>
          </ul>
        )}
        {st && (
          <div className="kstats">
            <div>
              <b>{st.possession?.home ?? 50}%</b>
              <span>possession</span>
            </div>
            <div>
              <b>
                {st.shots?.home ?? 0} – {st.shots?.away ?? 0}
              </b>
              <span>shots</span>
            </div>
            <div>
              <b>
                {st.corners?.home ?? 0} – {st.corners?.away ?? 0}
              </b>
              <span>corners</span>
            </div>
            {m.attendance != null && (
              <div>
                <b>{m.attendance.toLocaleString("en-US")}</b>
                <span>in the ground</span>
              </div>
            )}
          </div>
        )}
        {mine && (
          <div className="keep tkt2">
            <span>Keep the stub</span>
            <b>
              {ticketStub(b, stats)} {sc ? `${sc.home}–${sc.away}` : ""} · Row 90 · Seat +
            </b>
            <em>Ticket #90-{mine.ticket.id} · {money(mine.ticket.price_cents)}</em>
          </div>
        )}
        <button className="btn primary" onClick={() => navigate("/")}>
          Back to the board ({Math.max(0, left)})
        </button>
        {next && (
          <p className="next">
            Next up: {next.match.home_team} v {next.match.away_team} · {money(next.current_price_cents ?? next.price_cents)}
          </p>
        )}
      </motion.div>
      <span className="stamp big2">
        FULL
        <br />
        TIME
      </span>
    </main>
  );
}

function BroadcastEnded({ stats, b, mine }: { stats: LiveStats | null; b: Broadcast | null; mine: { ticket: Ticket } | null }) {
  const { schedule } = useApp();
  const m = { ...(stats?.match ?? {}), ...(b?.match ?? {}) };
  const refund = mine ? mine.ticket.refund_cents ?? mine.ticket.price_cents : null;
  const other = schedule?.live.find((x) => x.id !== b?.id);
  return (
    <main className="ended">
      <motion.div className="endcard bend" initial={{ y: 20, opacity: 0 }} animate={{ y: 0, opacity: 1 }}>
        <span className="ftpill warn">SIGNAL LOST{stats ? ` · ${stats.minute}'` : ""}</span>
        <h2>Broadcast ended</h2>
        <p className="sorry">
          Sorry. Our feed{m.venue ? ` from ${m.venue}` : ""} dropped
          {stats ? ` at ${stats.minute}'` : ""} and we couldn't get it back. The match is still being played; we just can't
          show it to you.
        </p>
        <div className="nosig">
          <i />
          <i />
          <i />
          <i />
          <i />
          <i />
          <i />
        </div>
        <div className="keep tkt2">
          <span>Your ticket</span>
          <b>{ticketStub(b, stats)} · Row 90 · Seat +</b>
          <em>{refund != null ? `${money(refund)} refund on its way` : "Every ticket for this broadcast is refunded."}</em>
        </div>
        <button className="btn primary" onClick={() => navigate("/")}>
          Back to home
        </button>
        {other && (
          <p className="next">
            Something else to watch: {short(other.match, "home")}{" "}
            {other.live ? `${other.live.score.home}–${other.live.score.away}` : "v"} {short(other.match, "away")}, live now
          </p>
        )}
      </motion.div>
    </main>
  );
}
