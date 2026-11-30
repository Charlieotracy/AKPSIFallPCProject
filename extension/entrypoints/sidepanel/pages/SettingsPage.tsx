import { useState } from "react";
import type { UserPreferences } from "../../../shared/types";

const STORAGE_KEY = "jev-preferences";

const defaults: UserPreferences = {
  preferredTime: "any",
  notificationChannel: "browser",
  calendarLinked: false,
};

function loadPreferences(): UserPreferences {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    return saved ? { ...defaults, ...JSON.parse(saved) } : defaults;
  } catch {
    return defaults;
  }
}

export default function SettingsPage() {
  const [preferences, setPreferences] = useState(loadPreferences);
  const [feedback, setFeedback] = useState("");

  function save() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(preferences));
      setFeedback("Preferences saved.");
    } catch {
      setFeedback("Unable to save preferences.");
    }
  }

  return (
    <main className="min-h-0 flex-1 overflow-y-auto p-4">
      <h2 className="text-xl font-bold">Settings</h2>
      <p className="mt-1 text-sm text-zinc-500">
        Personalize your scheduling experience.
      </p>

      <section className="mt-5 space-y-4 rounded-xl border border-zinc-200 bg-white p-4">
        <h3 className="font-semibold">Scheduling preferences</h3>

        <label className="block text-sm font-medium">
          Preferred time
          <select
            value={preferences.preferredTime}
            onChange={e => {
              setPreferences(p => ({
                ...p,
                preferredTime: e.target.value as UserPreferences["preferredTime"],
              }));
              setFeedback("");
            }}
            className="mt-2 w-full rounded-lg border border-zinc-200 bg-white p-2"
          >
            <option value="any">Any time</option>
            <option value="morning">Morning</option>
            <option value="afternoon">Afternoon</option>
            <option value="evening">Evening</option>
          </select>
        </label>

        <label className="block text-sm font-medium">
          Notification preference
          <select
            value={preferences.notificationChannel}
            onChange={e => {
              setPreferences(p => ({
                ...p,
                notificationChannel: e.target.value as UserPreferences["notificationChannel"],
              }));
              setFeedback("");
            }}
            className="mt-2 w-full rounded-lg border border-zinc-200 bg-white p-2"
          >
            <option value="browser">Browser</option>
            <option value="email">Email</option>
            <option value="both">Both</option>
          </select>
        </label>

        <button
          type="button"
          onClick={save}
          className="w-full rounded-lg bg-[#C5050C] py-2.5 text-sm font-semibold text-white hover:bg-red-800"
        >
          Save preferences
        </button>

        {feedback && <p role="status" className="text-sm text-zinc-600">{feedback}</p>}

        <p className="text-xs text-zinc-500">
          Preferences are saved locally. Live ranking and notification
          integration are pending.
        </p>
      </section>

      <section className="mt-4 rounded-xl border border-zinc-200 bg-white p-4">
        <h3 className="font-semibold">Calendar integration</h3>
        <p className="mt-2 text-sm text-zinc-500">Not connected</p>
        <button disabled className="mt-3 w-full rounded-lg border border-zinc-200 py-2 text-sm text-zinc-400">
          Connect calendar - coming soon
        </button>
      </section>

      <section className="mt-4 rounded-xl border border-zinc-200 bg-white p-4">
        <h3 className="font-semibold">Privacy and security</h3>
        <div className="mt-3 rounded-lg bg-zinc-50 p-3 text-xs leading-relaxed text-zinc-600">
          Jev uses Chrome side panel access and permission to communicate
          with the local development backend. UW website access and
          automated sign-in are not enabled in this frontend.
          Demo mode does not contact the scheduling API.
        </div>
        <ul className="mt-3 list-disc space-y-2 pl-4 text-sm text-zinc-600">
          <li>Never enter your NetID password into Jev.</li>
          <li>Authenticate through official UW websites.</li>
          <li>Booking requires explicit confirmation.</li>
          <li>Avoid sharing sensitive medical information.</li>
          <li>Jev does not purchase athletic tickets.</li>
        </ul>
      </section>
    </main>
  );
}

