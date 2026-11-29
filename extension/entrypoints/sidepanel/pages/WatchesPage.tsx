import { useState } from "react";
import type { Watch } from "../../../shared/types";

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

export default function WatchesPage() {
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

  function toggle(id: string) {
    update(watches.map(w =>
      w.id === id ? { ...w, active: !w.active } : w
    ));
  }

  function remove(id: string) {
    update(watches.filter(w => w.id !== id));
  }

  const active = watches.filter(w => w.active).length;

  return (
    <main className="min-h-0 flex-1 overflow-y-auto p-4">
      <h2 className="text-xl font-bold">Your watches</h2>
      <p className="mt-1 text-sm text-zinc-500">
        Manage the availability you want to monitor.
      </p>

      <div className="my-4 rounded-xl border border-zinc-200 bg-white p-4">
        <p className="text-3xl font-bold text-[#C5050C]">{active}</p>
        <p className="text-sm text-zinc-500">Active demo watches</p>
      </div>

      <p className="mb-4 rounded-lg bg-amber-50 p-3 text-xs text-amber-800">
        These are example watches. Live monitoring and notifications
        are not connected yet.
      </p>

      {error && <p role="alert" className="mb-3 text-sm text-red-700">{error}</p>}

      <div className="space-y-3">
        {watches.map(watch => (
          <article key={watch.id} className="rounded-xl border border-zinc-200 bg-white p-4">
            <div className="flex items-center justify-between gap-2">
              <h3 className="font-semibold">{watch.title}</h3>
              <span className={`rounded-full px-2 py-1 text-xs ${
                watch.active
                  ? "bg-green-50 text-green-700"
                  : "bg-zinc-100 text-zinc-600"
              }`}>
                {watch.active ? "Active" : "Paused"}
              </span>
            </div>

            <p className="mt-1 text-xs uppercase text-zinc-400">
              {watch.module}
            </p>

            <p className="mt-2 text-sm text-zinc-500">
              {watch.description}
            </p>

            <div className="mt-4 flex gap-2">
              <button
                type="button"
                onClick={() => toggle(watch.id)}
                className="flex-1 rounded-lg border border-zinc-200 py-2 text-sm font-medium hover:bg-zinc-50"
              >
                {watch.active ? "Pause" : "Resume"}
              </button>

              <button
                type="button"
                onClick={() => remove(watch.id)}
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
          <p className="mt-2 text-sm text-zinc-500">
            Your watches will appear here.
          </p>
          <button
            onClick={() => update(examples)}
            className="mt-4 text-sm font-semibold text-[#C5050C]"
          >
            Restore demo watches
          </button>
        </div>
      )}
    </main>
  );
}
