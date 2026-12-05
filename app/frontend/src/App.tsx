import { useEffect, useState } from "react";

// PLACEHOLDER page: the real UI gets built on top of this skeleton.
export default function App() {
  const [data, setData] = useState<unknown>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/schedule")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error(`HTTP ${r.status}`))))
      .then(setData)
      .catch((e) => setError(String(e)));
  }, []);

  return (
    <main className="min-h-screen bg-neutral-950 p-8 text-neutral-100">
      <h1 className="text-5xl font-extrabold tracking-tight">90+</h1>
      <p className="mt-2 text-neutral-400">GET /api/schedule</p>
      {error && <p className="mt-4 text-red-400">{error}</p>}
      <pre className="mt-4 overflow-auto rounded bg-neutral-900 p-4 text-sm">
        {JSON.stringify(data, null, 2)}
      </pre>
    </main>
  );
}
