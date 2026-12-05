import { useApp } from "./App";
import { api, errText } from "./api";
import { Chip, money, navigate, usePoll } from "./util";

export default function Tickets() {
  const { user, askLogin } = useApp();
  const { data, error } = usePoll(() => (user ? api.tickets() : Promise.resolve(null)), 15000, [user?.id]);

  if (!user)
    return (
      <main className="home2">
        <div className="h2row">
          <h2 className="dark">My tickets</h2>
        </div>
        <p className="empty-air">
          Log in to see your stubs.{" "}
          <button className="btn primary" onClick={() => askLogin()}>
            Log in
          </button>
        </p>
      </main>
    );

  return (
    <main className="home2">
      <div className="h2row">
        <h2 className="dark">
          My tickets <span className="count">{data?.length ?? 0}</span>
        </h2>
        <span className="sub">every stub you ever bought</span>
      </div>
      {error != null && <p className="err">{errText(error)}</p>}
      {data && data.length === 0 && <p className="empty-air">No stubs yet. The board is on the home page.</p>}
      <div className="stubs">
        {data?.map(({ ticket: t, broadcast: b }) => {
          const m = b.match;
          const refunded = t.refunded_at != null || b.status === "interrupted";
          const canWatch = !refunded && (b.status === "live" || b.status === "scheduled");
          return (
            <div key={t.id} className={`tstub ${refunded ? "refunded" : ""}`}>
              <span className="tadmit">ADMIT ONE</span>
              <div className="tmain">
                <div className="tteams">
                  <Chip color={m.home_color} /> <b>{m.home_team}</b> <span className="vs">v</span> <Chip color={m.away_color} />{" "}
                  <b>{m.away_team}</b>
                </div>
                <small>
                  #90-{t.id} · {new Date(b.starts_at).toLocaleString()} · {b.status}
                </small>
              </div>
              <div className="tprice">
                {refunded ? (
                  <em className="refund">Refunded {money(t.refund_cents ?? t.price_cents)}</em>
                ) : (
                  <b>{money(t.price_cents)}</b>
                )}
              </div>
              {canWatch ? (
                <button className="btn primary" onClick={() => navigate(`/watch/${b.id}`)}>
                  {b.status === "live" ? "Watch →" : "Wait for KO"}
                </button>
              ) : (
                <span className="tdone">{refunded ? "Signal lost" : "Full time"}</span>
              )}
            </div>
          );
        })}
      </div>
    </main>
  );
}
