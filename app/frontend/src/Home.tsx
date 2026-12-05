import { useEffect, useState } from "react";
import { useApp } from "./App";
import { api, type Broadcast, type Score } from "./api";
import { Chip, Form, discountPct, hhmm, matchMeta, mmss, money, navigate, priceNow, serverNow, short, useTick } from "./util";

const BLURBS = [
  "Feeling-out period. Full price, full match.",
  "Somebody in the away end has brought a drum. Nobody asked for the drum.",
  "Both keepers are already shouting at their defenders. Promising.",
  "Tidy, patient, slightly suspicious of each other.",
];

function liveMinute(b: Broadcast) {
  if (b.live) return b.live.minute;
  const el = (serverNow() - Date.parse(b.starts_at)) / 1000;
  return Math.max(0, Math.min(90, Math.floor((el * 90) / Math.max(1, b.match.duration_s))));
}

/** Until §15 `live` lands on /api/schedule, fill minute/score from live-stats. */
function useLiveFill(live: Broadcast[]) {
  const [fill, setFill] = useState<Record<number, { minute: number; score: Score }>>({});
  const need = live.filter((b) => !b.live).map((b) => b.id).join(",");
  useEffect(() => {
    if (!need) return;
    let alive = true;
    const run = () =>
      need.split(",").forEach((id) =>
        api
          .stats(Number(id))
          .then((s) => alive && setFill((f) => ({ ...f, [s.broadcast_id]: { minute: s.minute, score: s.score } })))
          .catch(() => {}),
      );
    run();
    const t = setInterval(run, 5000);
    return () => {
      alive = false;
      clearInterval(t);
    };
  }, [need]);
  return live.map((b) => (b.live || !fill[b.id] ? b : { ...b, live: fill[b.id] }));
}

export default function Home() {
  const { schedule, buy } = useApp();
  useTick(1000);
  const liveList = useLiveFill(schedule?.live ?? []);

  if (!schedule)
    return (
      <main className="home2">
        <div className="h2row">
          <h2>Warming up…</h2>
          <span className="sub">fetching the board</span>
        </div>
      </main>
    );

  const [hero, ...rest] = liveList;
  return (
    <main className="home2">
      <div className="h2row">
        <h2>
          On air <span className="count">{schedule.live.length}</span>
        </h2>
        <span className="sub">Tickets get cheaper every minute you miss.</span>
      </div>
      {hero ? (
        <div className={`grid2 ${rest.length ? "" : "solo"}`}>
          <Hero b={hero} onBuy={() => buy(hero)} />
          {rest.length > 0 && (
            <div className="side">
              {rest.map((b, i) => (
                <SmallCard key={b.id} b={b} i={i} onBuy={() => buy(b)} />
              ))}
            </div>
          )}
        </div>
      ) : (
        <div className="empty-air">
          <b>Nothing on air right now.</b> The next kick-off is below. Grab a seat early, price locks at KO.
        </div>
      )}

      <div className="h2row soon" id="soon">
        <h2 className="dark">Kicking off soon</h2>
        <span className="sub">next 20 min · pre-match price locks at KO</span>
      </div>
      {schedule.upcoming.length === 0 && <p className="empty-air">No kick-offs scheduled. The scheduler is having a lie-down.</p>}
      {schedule.upcoming.map((b) => (
        <Upcoming key={b.id} b={b} onBuy={() => buy(b)} />
      ))}
    </main>
  );
}

function Hero({ b, onBuy }: { b: Broadcast; onBuy: () => void }) {
  const m = b.match;
  const min = liveMinute(b);
  const pct = discountPct(b);
  const p = priceNow(b);
  const meta = matchMeta(m);
  return (
    <article className="hero2">
      <div className="hthumb">
        <div className="mini-pitch" />
        {pct > 0 && (
          <span className="stamp">
            PRICE DROPPING
            <br />
            <b>−{pct}%</b>
          </span>
        )}
        <div className="hscore">
          <div className="hl">
            <Chip color={m.home_color} />
            <b>{short(m, "home")}</b>
            <em>
              <Form form={m.home_form} />
            </em>
          </div>
          <div className="hnum">
            {b.live ? b.live.score.home : "–"}
            <span>–</span>
            {b.live ? b.live.score.away : "–"}
          </div>
          <div className="hl r">
            <Chip color={m.away_color} />
            <b>{short(m, "away")}</b>
            <em>
              <Form form={m.away_form} />
            </em>
          </div>
        </div>
        <span className="hmin">
          <span className="pulse" />
          {min}'
        </span>
      </div>
      <div className="hbody">
        <div className="hmeta">
          {m.home_team} v {m.away_team}
          {meta.length > 0 && " · "}
          {meta.map((x, i) => (
            <span key={i}>
              {i === 0 ? <b>{x}</b> : x}
              {i < meta.length - 1 ? " · " : ""}
            </span>
          ))}
          {meta.length === 0 && ` · ${m.competition}`}
        </div>
        <p className="hline">“{m.tagline || "Ninety minutes, no adverts, one slightly overexcited ticker."}”</p>
        <div className="hfoot">
          <div className="heat2">
            {b.tickets_sold != null && <span>{b.tickets_sold.toLocaleString("en-US")} tickets sold</span>}
          </div>
          {b.has_ticket ? (
            <>
              <div className="price2">
                <em>You're in.</em>
              </div>
              <button className="btn primary" onClick={onBuy}>
                Back to it →
              </button>
            </>
          ) : (
            <>
              <div className="price2">
                <em>Jump in at {min}'</em>
                <b>{money(p)}</b>
                {p != null && p < b.price_cents && <s>{money(b.price_cents)}</s>}
              </div>
              <button className="btn primary" onClick={onBuy}>
                I'm in — {money(p)}
              </button>
            </>
          )}
        </div>
      </div>
    </article>
  );
}

function SmallCard({ b, i, onBuy }: { b: Broadcast; i: number; onBuy: () => void }) {
  const m = b.match;
  const p = priceNow(b);
  return (
    <article className={`sm ${b.has_ticket ? "mine" : i % 2 ? "quiet" : ""}`}>
      {b.has_ticket && <span className="tagstk">YOURS</span>}
      <div className="srow1">
        <span className="livepill">
          <span className="pulse" />
          LIVE
        </span>
        <b className="mn">{liveMinute(b)}'</b>
      </div>
      <div className="team">
        <Chip color={m.home_color} />
        <span className="code">{short(m, "home")}</span>
        <span className="name">{m.home_team}</span>
        <span className="sc">{b.live?.score.home ?? "–"}</span>
      </div>
      <div className="team">
        <Chip color={m.away_color} />
        <span className="code">{short(m, "away")}</span>
        <span className="name">{m.away_team}</span>
        <span className="sc">{b.live?.score.away ?? "–"}</span>
      </div>
      <p className="blurb">{m.tagline || BLURBS[b.id % BLURBS.length]}</p>
      {b.has_ticket ? (
        <button className="btn primary" onClick={onBuy}>
          Back to it →
        </button>
      ) : (
        <div className="sfoot">
          <span>
            <b>{money(p)}</b> {p != null && p < b.price_cents && <s className="was">{money(b.price_cents)}</s>}
          </span>
          <button className="btn ghost" onClick={onBuy}>
            Grab a seat
          </button>
        </div>
      )}
    </article>
  );
}

function Upcoming({ b, onBuy }: { b: Broadcast; onBuy: () => void }) {
  const m = b.match;
  const left = (Date.parse(b.starts_at) - serverNow()) / 1000;
  const p = priceNow(b);
  const sub: string[] = [];
  if (m.venue) sub.push(m.venue);
  if (m.head_to_head) sub.push(`H2H ${m.head_to_head.home_wins}W ${m.head_to_head.draws}D ${m.head_to_head.away_wins}L`);
  if (b.tickets_sold != null) sub.push(`sold ${b.tickets_sold.toLocaleString("en-US")}`);
  if (!sub.length) sub.push(m.competition);
  const tag = m.competition && /derby/i.test(m.tagline ?? "") ? "DERBY" : b.price_cents <= 300 ? "CHEAP SEATS" : null;
  return (
    <div className="up2">
      <div className="cd2">
        <b>{left > 0 ? mmss(left) : "KO!"}</b>
        <small>KO {hhmm(b.starts_at)}</small>
      </div>
      <div className="ut">
        <Chip color={m.home_color} />
        <b>{m.home_team}</b>
        <span className="vs">v</span>
        <Chip color={m.away_color} />
        <b>{m.away_team}</b>
        {tag && <span className="tag">{tag}</span>}
        <small>{sub.join(" · ")}</small>
      </div>
      <div className="uprice">
        {money(p)}
        {p != null && p < b.price_cents && <s className="was">{money(b.price_cents)}</s>}
      </div>
      {b.has_ticket ? (
        <button className="btn primary" onClick={() => navigate(`/watch/${b.id}`)}>
          Got it · wait here
        </button>
      ) : (
        <button className="btn ghost" onClick={onBuy}>
          Hold my seat
        </button>
      )}
    </div>
  );
}
