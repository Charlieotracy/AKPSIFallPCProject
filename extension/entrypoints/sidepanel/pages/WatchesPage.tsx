import { useCallback, useEffect, useState } from "react";
import type { AlertOut, Watch, WatchOut } from "../../../shared/types";
import {
  checkWatchNow,
  deleteWatch,
  listAlerts,
  listWatches,
  setWatchActive,
} from "../apiClient";

const STORAGE_KEY = "jev-demo-watches";

const examples: Watch[] = [
  {
    id: "demo-1",
    module: "courses",
    title: "CS 577",
    description: "Monitor open course sections",
    active: true,
  },
  {
    id: "demo-2",
    module: "cbtf",
    title: "CS 354 Exam",
    description: "Monitor available exam slots",
    active: true,
  },
];

function loadWatches(): Watch[] {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    return saved ? JSON.parse(saved) : examples;
  } catch {
    return examples;
  }
}

export default function WatchesPage({ mode }: { mode: "demo" | "live" }) {
  return mode === "live" ? <LiveWatches /> : <DemoWatches />;
}

const STATUS_STYLE: Record<WatchOut["status"], string> = {
  active: "bg-green-50 text-green-700",
  paused: "bg-zinc-100 text-zinc-600",
  triggered: "bg-red-50 text-[#C5050C]",
};
const STATUS_TEXT: Record<WatchOut["status"], string> = {
  active: "Watching",
  paused: "Paused",
  triggered: "Seat opened",
};

function LiveWatches() {
  const [watches, setWatches] = useState<WatchOut[]>([]);
  const [alerts, setAlerts] = useState<AlertOut[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    try {
      const [w, a] = await Promise.all([listWatches(), listAlerts()]);
      setWatches(w);
      setAlerts(a);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't load watches.");
    } finally {
      setLoaded(true);
    }
  }, []);

  useEffect(() => {
    void refresh();
    const timer = setInterval(() => void refresh(), 10000);
    return () => clearInterval(timer);
  }, [refresh]);

  async function act(id: string, work: () => Promise<unknown>) {
    setBusy(id);
    try {
      await work();
      await refresh();
      // Let the background turn any new alert into a browser notification now.
      await browser.runtime.sendMessage({ type: "alerts:poll" }).catch(() => undefined);
    } catch (err) {
      setError(err instanceof Error ? err.message : "That didn't work.");
    } finally {
      setBusy(null);
    }
  }

  const active = watches.filter((w) => w.status === "active").length;

  return (
    <main className="min-h-0 flex-1 overflow-y-auto p-4">
      <h2 className="text-xl font-bold">Your watches</h2>
      <p className="mt-1 text-sm text-zinc-500">
        Saved on the backend and checked in the background. One alert per opening.
      </p>

      <div className="my-4 rounded-xl border border-zinc-200 bg-white p-4">
        <p className="text-3xl font-bold text-[#C5050C]">{active}</p>
        <p className="text-sm text-zinc-500">Active watches</p>
      </div>

      {error && <p role="alert" className="mb-3 text-sm text-red-700">{error}</p>}

      {alerts.length > 0 && (
        <section aria-label="Alerts" className="mb-4 space-y-2">
          <h3 className="text-xs font-semibold uppercase tracking-wide text-zinc-500">Alerts</h3>
          {alerts.map((alert) => (
            <article key={alert.id} className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm">
              <p className="font-semibold text-[#C5050C]">{alert.title}</p>
              <p className="mt-1 text-zinc-700">{alert.message}</p>
              <p className="mt-1 text-xs text-zinc-500">{new Date(alert.created_at).toLocaleString()}</p>
            </article>
          ))}
        </section>
      )}

      <div className="space-y-3">
        {watches.map((watch) => (
          <article key={watch.id} className="rounded-xl border border-zinc-200 bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <h3 className="font-semibold">{watch.title}</h3>
              <span className={`rounded-full px-2 py-1 text-xs ${STATUS_STYLE[watch.status]}`}>
                {STATUS_TEXT[watch.status]}
              </span>
            </div>
            <p className="mt-1 text-xs uppercase text-zinc-400">{watch.module}</p>
            <p className="mt-2 text-sm text-zinc-500">
              {watch.last_open_seats ? `${watch.last_open_seats} open seats` : "No open seats"} ·{" "}
              {watch.last_checked_at
                ? `checked ${new Date(watch.last_checked_at).toLocaleTimeString()}`
                : "not checked yet"}
            </p>
            <div className="mt-4 flex gap-2">
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => void act(watch.id, () => setWatchActive(watch.id, watch.status !== "active"))}
                className="flex-1 rounded-lg border border-zinc-200 py-2 text-sm font-medium hover:bg-zinc-50 disabled:opacity-40"
              >
                {watch.status === "active" ? "Pause" : "Resume"}
              </button>
              <button
                type="button"
                disabled={busy !== null || watch.status !== "active"}
                onClick={() => void act(watch.id, () => checkWatchNow(watch.id))}
                className="flex-1 rounded-lg border border-zinc-200 py-2 text-sm font-medium hover:bg-zinc-50 disabled:opacity-40"
              >
                Check now
              </button>
              <button
                type="button"
                disabled={busy !== null}
                onClick={() => void act(watch.id, () => deleteWatch(watch.id))}
                className="rounded-lg px-3 py-2 text-sm text-red-700 hover:bg-red-50 disabled:opacity-40"
              >
                Delete
              </button>
            </div>
          </article>
        ))}
      </div>

      {loaded && watches.length === 0 && !error && (
        <div className="rounded-xl border border-dashed border-zinc-300 p-6 text-center">
          <h3 className="font-semibold">No watches yet</h3>
          <p className="mt-2 text-sm text-zinc-500">
            Ask Jev to watch a section, or press "Watch for an open seat" on a full section.
          </p>
        </div>
      )}
    </main>
  );
}

function DemoWatches() {
  const [watches, setWatches] = useState<Watch[]>(loadWatches);
  const [error, setError] = useState("");

  function update(next: Watch[]) {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(next));
      setWatches(next);
      setError("");
    } catch {
      setError("Unable to save changes.");
    }
  }

  const active = watches.filter((w) => w.active).length;

  return (
    <main className="min-h-0 flex-1 overflow-y-auto p-4">
      <h2 className="text-xl font-bold">Your watches</h2>
      <p className="mt-1 text-sm text-zinc-500">Manage the availability you want to monitor.</p>

      <div className="my-4 rounded-xl border border-zinc-200 bg-white p-4">
        <p className="text-3xl font-bold text-[#C5050C]">{active}</p>
        <p className="text-sm text-zinc-500">Active demo watches</p>
      </div>

      <p className="mb-4 rounded-lg bg-amber-50 p-3 text-xs text-amber-800">
        Demo mode: these are example watches stored in this panel only. Switch to Live for real
        watches and alerts.
      </p>

      {error && <p role="alert" className="mb-3 text-sm text-red-700">{error}</p>}

      <div className="space-y-3">
        {watches.map((watch) => (
          <article key={watch.id} className="rounded-xl border border-zinc-200 bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <h3 className="font-semibold">{watch.title}</h3>
              <span
                className={`rounded-full px-2 py-1 text-xs ${
                  watch.active ? "bg-green-50 text-green-700" : "bg-zinc-100 text-zinc-600"
                }`}
              >
                {watch.active ? "Active" : "Paused"}
              </span>
            </div>
            <p className="mt-1 text-xs uppercase text-zinc-400">{watch.module}</p>
            <p className="mt-2 text-sm text-zinc-500">{watch.description}</p>
            <div className="mt-4 flex gap-2">
              <button
                type="button"
                onClick={() =>
                  update(watches.map((w) => (w.id === watch.id ? { ...w, active: !w.active } : w)))
                }
                className="flex-1 rounded-lg border border-zinc-200 py-2 text-sm font-medium hover:bg-zinc-50"
              >
                {watch.active ? "Pause" : "Resume"}
              </button>
              <button
                type="button"
                onClick={() => update(watches.filter((w) => w.id !== watch.id))}
                className="rounded-lg px-3 py-2 text-sm text-red-700 hover:bg-red-50"
              >
                Delete
              </button>
            </div>
          </article>
        ))}
      </div>

      {watches.length === 0 && (
        <div className="rounded-xl border border-dashed border-zinc-300 p-6 text-center">
          <h3 className="font-semibold">No watches yet</h3>
          <p className="mt-2 text-sm text-zinc-500">Your watches will appear here.</p>
          <button onClick={() => update(examples)} className="mt-4 text-sm font-semibold text-[#C5050C]">
            Restore demo watches
          </button>
        </div>
      )}
    </main>
  );
}
