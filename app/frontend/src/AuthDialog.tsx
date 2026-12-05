import * as Dialog from "@radix-ui/react-dialog";
import { useState } from "react";
import { api, auth, errText } from "./api";

export default function AuthDialog({ open, onClose, onDone }: { open: boolean; onClose: () => void; onDone: () => void }) {
  const [mode, setMode] = useState<"login" | "register">("register");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErr(null);
    setBusy(true);
    try {
      if (mode === "register") await api.register(email, password, name);
      const t = await api.login(email, password);
      auth.set(t.access_token);
      setPassword("");
      onDone();
    } catch (ex) {
      setErr(errText(ex));
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="overlay" />
        <Dialog.Content className="modal dlg" aria-describedby={undefined}>
          <div className="mhead">
            <span className="livepill">{mode === "register" ? "NEW HERE" : "WELCOME BACK"}</span>
            <Dialog.Close className="x" aria-label="Close">
              ×
            </Dialog.Close>
          </div>
          <Dialog.Title asChild>
            <h3>{mode === "register" ? "Get a wallet for your stubs." : "Show your season pass."}</h3>
          </Dialog.Title>
          <form onSubmit={submit} className="fcol">
            {mode === "register" && (
              <label>
                Display name
                <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={40} name="display_name" />
              </label>
            )}
            <label>
              Email
              <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required name="email" />
            </label>
            <label>
              <span>
                Password {mode === "register" && <em className="hint">(8+ characters)</em>}
              </span>
              <input
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                minLength={mode === "register" ? 8 : 1}
                name="password"
              />
            </label>
            {err && <p className="err">{err}</p>}
            <button className="btn primary wide" disabled={busy} type="submit">
              {busy ? "One sec…" : mode === "register" ? "Create account" : "Log in"}
            </button>
          </form>
          <p className="fine">
            {mode === "register" ? "Already have an account? " : "No account yet? "}
            <button
              className="linkbtn"
              onClick={() => {
                setErr(null);
                setMode(mode === "register" ? "login" : "register");
              }}
            >
              {mode === "register" ? "Log in" : "Sign up"}
            </button>
          </p>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
