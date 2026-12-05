import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { api, auth, type Broadcast, type Schedule } from "./api";
import { navigate, setServerNow, short, usePoll } from "./util";
import Home from "./Home";
import Watch from "./Watch";
import Tickets from "./Tickets";
import AuthDialog from "./AuthDialog";
import Checkout from "./Checkout";

type User = { id: number; email: string; display_name: string };
type Ctx = {
  user: User | null;
  schedule: Schedule | null;
  refreshSchedule: () => void;
  purchases: number;
  askLogin: (then?: () => void) => void;
  buy: (b: Broadcast) => void;
  logout: () => void;
};
const AppCtx = createContext<Ctx>(null as unknown as Ctx);
export const useApp = () => useContext(AppCtx);

function usePath() {
  const [path, setPath] = useState(window.location.pathname);
  useEffect(() => {
    const on = () => setPath(window.location.pathname);
    window.addEventListener("popstate", on);
    return () => window.removeEventListener("popstate", on);
  }, []);
  return path;
}

export default function App() {
  const path = usePath();
  const [user, setUser] = useState<User | null>(null);
  const [authOpen, setAuthOpen] = useState<null | { then?: () => void }>(null);
  const [checkout, setCheckout] = useState<Broadcast | null>(null);
  const [authVer, setAuthVer] = useState(0);
  const [purchases, setPurchases] = useState(0);

  const loadMe = useCallback(() => {
    if (!auth.get()) return setUser(null);
    api.me().then(setUser).catch(() => setUser(null));
  }, []);
  useEffect(() => {
    loadMe();
    const on = () => {
      setUser(null);
      setAuthVer((v) => v + 1);
    };
    window.addEventListener("np-auth", on);
    return () => window.removeEventListener("np-auth", on);
  }, [loadMe]);

  const sched = usePoll(
    () =>
      api.schedule().then((s) => {
        setServerNow(s.now);
        return s;
      }),
    10000,
    [authVer],
  );

  const askLogin = (then?: () => void) => setAuthOpen({ then });
  const buy = (b: Broadcast) => {
    if (b.has_ticket) return navigate(`/watch/${b.id}`);
    if (!auth.get()) return askLogin(() => setCheckout(b));
    setCheckout(b);
  };
  const logout = () => {
    auth.clear();
    setUser(null);
    setAuthVer((v) => v + 1);
    navigate("/");
  };

  const ctx: Ctx = { user, schedule: sched.data, refreshSchedule: sched.refresh, purchases, askLogin, buy, logout };
  const watchMatch = /^\/watch\/(\d+)/.exec(path);
  const onWatch = !!watchMatch;

  return (
    <AppCtx.Provider value={ctx}>
      <div className="app">
        <Header path={path} slim={onWatch} />
        <Ticker schedule={sched.data} />
        {watchMatch ? (
          <Watch key={watchMatch[1]} id={Number(watchMatch[1])} />
        ) : path.startsWith("/tickets") ? (
          <Tickets />
        ) : (
          <Home />
        )}
        <footer className="foot2">
          <span>
            90<i>+</i> · a CMPE48A cloud project
          </span>
          <span>
            Video: “Big Buck Bunny” © Blender Foundation, CC BY 3.0 · Teams, players, venues and match data are
            fictional and generated.
          </span>
        </footer>
        <Grain />
      </div>
      <AuthDialog
        open={!!authOpen}
        onClose={() => setAuthOpen(null)}
        onDone={() => {
          const then = authOpen?.then;
          setAuthOpen(null);
          loadMe();
          setAuthVer((v) => v + 1);
          then?.();
        }}
      />
      <Checkout
        broadcast={checkout}
        onClose={() => setCheckout(null)}
        onBought={(b) => {
          setCheckout(null);
          setPurchases((n) => n + 1);
          sched.refresh();
          navigate(`/watch/${b.id}`);
        }}
      />
    </AppCtx.Provider>
  );
}

function Header({ path, slim }: { path: string; slim: boolean }) {
  const { user, askLogin, logout, schedule } = useApp();
  const [menu, setMenu] = useState(false);
  const wid = /^\/watch\/(\d+)/.exec(path)?.[1];
  const watching = wid && schedule ? [...schedule.live, ...schedule.upcoming].find((b) => b.id === Number(wid)) : null;
  const stubs = schedule ? [...schedule.live, ...schedule.upcoming].filter((b) => b.has_ticket).length : 0;
  const initials = user
    ? user.display_name
        .split(/\s+/)
        .map((w) => w[0])
        .join("")
        .slice(0, 2)
        .toUpperCase()
    : "";
  const link = (to: string, label: string, on: boolean) => (
    <a
      href={to}
      className={on ? "on" : ""}
      onClick={(e) => {
        e.preventDefault();
        const [p, hash] = to.split("#");
        navigate(p || "/");
        if (hash) setTimeout(() => document.getElementById(hash)?.scrollIntoView({ behavior: "smooth" }), 50);
      }}
    >
      {label}
    </a>
  );
  return (
    <header className={`top ${slim ? "slim" : ""}`}>
      <a
        href="/"
        className="logo"
        onClick={(e) => {
          e.preventDefault();
          navigate("/");
        }}
      >
        <b>90</b>
        <i>+</i>
      </a>
      <nav>
        {link("/", "Live", path === "/" || path.startsWith("/watch"))}
        {link("/#soon", "Upcoming", false)}
        {link("/tickets", "My tickets", path.startsWith("/tickets"))}
      </nav>
      <div className="right">
        {watching && watching.has_ticket && (
          <div className="stub2">
            <span>ADMIT ONE</span>
            {short(watching.match, "home")} v {short(watching.match, "away")}
            <em>ROW 90 · SEAT +</em>
          </div>
        )}
        {user ? (
          <>
            <span className="wallet">
              {stubs} stub{stubs === 1 ? "" : "s"} in wallet
            </span>
            <div className="umenu">
              <button className="avatar" onClick={() => setMenu((m) => !m)} title={user.display_name}>
                {initials || "?"}
              </button>
              {menu && (
                <div className="umenu-pop" onMouseLeave={() => setMenu(false)}>
                  <b>{user.display_name}</b>
                  <button
                    onClick={() => {
                      setMenu(false);
                      navigate("/tickets");
                    }}
                  >
                    My tickets
                  </button>
                  <button
                    onClick={() => {
                      setMenu(false);
                      logout();
                    }}
                  >
                    Log out
                  </button>
                </div>
              )}
            </div>
          </>
        ) : (
          <button className="btn primary sm-btn" onClick={() => askLogin()}>
            Log in / Sign up
          </button>
        )}
      </div>
    </header>
  );
}

function Ticker({ schedule }: { schedule: Schedule | null }) {
  const items: JSX.Element[] = [];
  if (schedule) {
    for (const b of schedule.live) {
      const m = b.match;
      const sc = b.live?.score;
      items.push(
        <span key={`l${b.id}`}>
          <b className="hot">{b.live ? `${b.live.minute}'` : "LIVE"}</b> {short(m, "home")}{" "}
          {sc ? `${sc.home}–${sc.away}` : "v"} {short(m, "away")}
        </span>,
      );
    }
    for (const b of schedule.upcoming) {
      const m = b.match;
      const d = new Date(b.starts_at);
      items.push(
        <span key={`u${b.id}`}>
          <b>
            KO {String(d.getHours()).padStart(2, "0")}:{String(d.getMinutes()).padStart(2, "0")}
          </b>{" "}
          {short(m, "home")} v {short(m, "away")} · ${(b.price_cents / 100).toFixed(2)}
        </span>,
      );
    }
  }
  if (!items.length) items.push(<span key="x">Warming up the wire…</span>);
  const row = items.flatMap((it, i) => [it, <span key={`s${i}`} className="sep">✦</span>]);
  return (
    <div className="ticker">
      <span className="tlabel">MATCHDAY WIRE</span>
      <div className="tviewport">
        <div className="tmove2">
          <div className="tset">{row}</div>
          <div className="tset" aria-hidden>
            {row}
          </div>
        </div>
      </div>
    </div>
  );
}

function Grain() {
  return (
    <svg className="grain" xmlns="http://www.w3.org/2000/svg" aria-hidden>
      <filter id="n">
        <feTurbulence type="fractalNoise" baseFrequency=".9" numOctaves={2} stitchTiles="stitch" />
        <feColorMatrix values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 .55 0" />
      </filter>
      <rect width="100%" height="100%" filter="url(#n)" />
    </svg>
  );
}
