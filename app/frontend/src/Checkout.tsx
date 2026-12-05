import * as Dialog from "@radix-ui/react-dialog";
import { useEffect, useState } from "react";
import { ApiError, api, errText, type Broadcast } from "./api";
import { Chip, money, navigate, serverNow, useTick } from "./util";

const ord = (n: number) => {
  const s = n % 100 >= 11 && n % 100 <= 13 ? "th" : (["th", "st", "nd", "rd"][n % 10] ?? "th");
  return `${n}${s}`;
};

export default function Checkout({
  broadcast: b,
  onClose,
  onBought,
}: {
  broadcast: Broadcast | null;
  onClose: () => void;
  onBought: (b: Broadcast) => void;
}) {
  const [name, setName] = useState("");
  const [card, setCard] = useState("4242 4242 4242 4242");
  const [exp, setExp] = useState("12 / 28");
  const [cvc, setCvc] = useState("123");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setErr(null), [b?.id]);
  useTick(1000);

  if (!b) return <Dialog.Root open={false} />;
  const m = b.match;
  // §15.2 late-join price, recomputed every second (the schedule poll can be ~10 s stale)
  const elapsed = Math.min(m.duration_s, Math.max(0, (serverNow() - Date.parse(b.starts_at)) / 1000));
  const live = serverNow() >= Date.parse(b.starts_at);
  const p = live ? Math.floor(b.price_cents * Math.max(0.5, 1 - elapsed / Math.max(1, m.duration_s))) : b.price_cents;
  const minute = live ? Math.min(90, Math.floor((elapsed * 90) / Math.max(1, m.duration_s))) : 0;
  const off = b.price_cents - p;

  const pay = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    setBusy(true);
    try {
      await api.purchase(b.id, card);
      onBought(b);
    } catch (ex) {
      if (ex instanceof ApiError && ex.code === "already_owned") {
        onClose();
        navigate(`/watch/${b.id}`);
        return;
      }
      setErr(errText(ex));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog.Root open onOpenChange={(o) => !o && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="modal tkt dlg" aria-describedby={undefined}>
          <div className="perf" />
          <div className="mhead">
            <span className="livepill">
              {live ? (
                <>
                  <span className="pulse" />
                  LIVE · {minute}'
                </>
              ) : (
                "PRE-MATCH"
              )}
            </span>
            <Dialog.Close className="x" aria-label="Close">
              ×
            </Dialog.Close>
          </div>
          <Dialog.Title asChild>
            <h3>
              One seat,
              <br />
              coming up.
            </h3>
          </Dialog.Title>
          <div className="mmatch">
            <Chip color={m.home_color} />
            <b>{m.home_team}</b>
            <span className="mscore">{b.live ? `${b.live.score.home} – ${b.live.score.away}` : "v"}</span>
            <b>{m.away_team}</b>
            <Chip color={m.away_color} />
          </div>
          <div className="bill">
            <div>
              <span>Full match</span>
              {off > 0 ? <s>{money(b.price_cents)}</s> : <span>{money(b.price_cents)}</span>}
            </div>
            {off > 0 && (
              <div>
                <span>You missed {minute} minutes</span>
                <span>−{money(off)}</span>
              </div>
            )}
            <div className="tot">
              <span>You pay</span>
              <b>{money(p)}</b>
            </div>
          </div>
          <form onSubmit={pay} className="fcol">
            <label>
              Name on card
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="A. Fan" name="cc-name" />
            </label>
            <label>
              Card number
              <input value={card} onChange={(e) => setCard(e.target.value)} inputMode="numeric" name="card_number" />
            </label>
            <div className="two">
              <label>
                Expiry
                <input value={exp} onChange={(e) => setExp(e.target.value)} />
              </label>
              <label>
                CVC
                <input value={cvc} onChange={(e) => setCvc(e.target.value)} type="password" />
              </label>
            </div>
            {err && <p className="err">{err}</p>}
            <button className="btn primary wide" disabled={busy} type="submit">
              {busy ? "Printing your stub…" : live ? `Pay ${money(p)} · take me to the ${ord(minute + 1)} minute` : `Pay ${money(p)} · hold my seat`}
            </button>
          </form>
          <p className="fine">Demo checkout, nothing is charged. Valid for this broadcast only. If the stream dies, you get a refund.</p>
          <span className="stamp s2">
            ROW 90
            <br />
            SEAT +
          </span>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
