import { useEffect, useState } from "react";
import type { BackendPreferences, BackendStatus, UserPreferences } from "../../../shared/types";
import { getPreferences, getStatus, putPreferences } from "../apiClient";
import {
  DEFAULT_BACKEND_URL,
  ensureHostPermission,
  getBackendConfig,
  saveBackendConfig,
} from "../../../lib/config";
import {
  ENROLL_ORIGIN,
  probeEnrollApi,
  probeVerdict,
  type ProbeResult,
} from "../../../lib/adapters/enrollProbe";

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

interface Props {
  mode: "demo" | "live";
  onConnectionChange?: () => void;
}

export default function SettingsPage({ mode, onConnectionChange }: Props) {
  const [preferences, setPreferences] = useState(loadPreferences);
  const [avoidFridays, setAvoidFridays] = useState(false);
  const [feedback, setFeedback] = useState("");

  const [baseUrl, setBaseUrl] = useState(DEFAULT_BACKEND_URL);
  const [hasToken, setHasToken] = useState(false);
  const [tokenInput, setTokenInput] = useState("");
  const [connection, setConnection] = useState("");
  const [status, setStatus] = useState<BackendStatus | null>(null);

  useEffect(() => {
    void getBackendConfig().then((config) => {
      setBaseUrl(config.baseUrl);
      setHasToken(Boolean(config.token));
    });
    if (mode === "live") {
      getPreferences()
        .then((p) => {
          setPreferences((prev) => ({
            ...prev,
            preferredTime: p.preferred_time,
            notificationChannel: p.notification_channel,
          }));
          setAvoidFridays(p.avoid_fridays);
        })
        .catch(() => setFeedback("Using preferences saved in this panel; the backend is unreachable."));
    }
  }, [mode]);

  async function save() {
    try {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(preferences));
      if (mode === "live") {
        // Partial: the semester is chosen in the chat, so it isn't sent (or reset) here.
        const body: Partial<BackendPreferences> = {
          preferred_time: preferences.preferredTime,
          notification_channel: preferences.notificationChannel,
          avoid_fridays: avoidFridays,
        };
        await putPreferences(body);
        setFeedback("Preferences saved. New searches are ranked with them.");
      } else {
        setFeedback("Preferences saved in this panel (demo mode).");
      }
    } catch (err) {
      setFeedback(err instanceof Error ? err.message : "Unable to save preferences.");
    }
  }

  async function saveConnection(clearToken = false) {
    setConnection("");
    try {
      const normalized = new URL(baseUrl.trim()).origin;
      if (normalized !== new URL(DEFAULT_BACKEND_URL).origin && !(await ensureHostPermission(normalized))) {
        setConnection("Permission to reach that backend was not granted.");
        return;
      }
      const next = await saveBackendConfig({
        baseUrl: normalized,
        ...(clearToken ? { token: null } : tokenInput.trim() ? { token: tokenInput } : {}),
      });
      setBaseUrl(next.baseUrl);
      setHasToken(Boolean(next.token));
      setTokenInput("");
      onConnectionChange?.();
      await testConnection();
    } catch (err) {
      setConnection(err instanceof Error ? err.message : "Invalid backend URL.");
    }
  }

  const [probing, setProbing] = useState(false);
  const [probeNote, setProbeNote] = useState("");
  const [probeResults, setProbeResults] = useState<ProbeResult[]>([]);

  async function testLiveCourses() {
    setProbing(true);
    setProbeResults([]);
    setProbeNote("");
    try {
      // Must be requested from this click: Chrome only shows the prompt on a user gesture.
      if (!(await ensureHostPermission(ENROLL_ORIGIN))) {
        setProbeNote("Permission to reach public.enroll.wisc.edu was not granted.");
        return;
      }
      const results = await probeEnrollApi();
      setProbeResults(results);
      setProbeNote(probeVerdict(results));
    } finally {
      setProbing(false);
    }
  }

  async function testConnection() {
    try {
      const s = await getStatus();
      setStatus(s);
      setConnection(`Connected as ${s.user}.`);
    } catch (err) {
      setStatus(null);
      setConnection(err instanceof Error ? err.message : "Connection failed.");
    }
  }

  return (
    <main className="min-h-0 flex-1 overflow-y-auto p-4">
      <h2 className="text-xl font-bold">Settings</h2>
      <p className="mt-1 text-sm text-zinc-500">Personalize your scheduling experience.</p>

      <section className="mt-5 space-y-4 rounded-xl border border-zinc-200 bg-white p-4">
        <h3 className="font-semibold">Scheduling preferences</h3>

        <label className="block text-sm font-medium">
          Preferred time
          <select
            value={preferences.preferredTime}
            onChange={(e) => {
              setPreferences((p) => ({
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

        <label className="flex items-center gap-2 text-sm font-medium">
          <input
            type="checkbox"
            checked={avoidFridays}
            onChange={(e) => {
              setAvoidFridays(e.target.checked);
              setFeedback("");
            }}
          />
          Avoid Fridays
        </label>

        <label className="block text-sm font-medium">
          Notification preference
          <select
            value={preferences.notificationChannel}
            onChange={(e) => {
              setPreferences((p) => ({
                ...p,
                notificationChannel: e.target.value as UserPreferences["notificationChannel"],
              }));
              setFeedback("");
            }}
            className="mt-2 w-full rounded-lg border border-zinc-200 bg-white p-2"
          >
            <option value="browser">Browser</option>
            <option value="email">Email (not built yet; browser alerts still show)</option>
            <option value="both">Both</option>
          </select>
        </label>

        <button
          type="button"
          onClick={() => void save()}
          className="w-full rounded-lg bg-[#C5050C] py-2.5 text-sm font-semibold text-white hover:bg-red-800"
        >
          Save preferences
        </button>

        {feedback && <p role="status" className="text-sm text-zinc-600">{feedback}</p>}
      </section>

      <section className="mt-4 space-y-3 rounded-xl border border-zinc-200 bg-white p-4">
        <h3 className="font-semibold">Backend connection</h3>
        <label className="block text-sm font-medium">
          Backend URL
          <input
            value={baseUrl}
            onChange={(e) => setBaseUrl(e.target.value)}
            className="mt-2 w-full rounded-lg border border-zinc-200 p-2 text-sm"
          />
        </label>
        <label className="block text-sm font-medium">
          API token {hasToken ? "(saved; enter a new one to replace it)" : "(optional for a local dev backend)"}
          <input
            type="password"
            autoComplete="off"
            value={tokenInput}
            onChange={(e) => setTokenInput(e.target.value)}
            placeholder={hasToken ? "••••••••" : "jevuw_..."}
            className="mt-2 w-full rounded-lg border border-zinc-200 p-2 text-sm"
          />
        </label>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => void saveConnection()}
            className="flex-1 rounded-lg border border-[#C5050C] py-2 text-sm font-semibold text-[#C5050C] hover:bg-red-50"
          >
            Save and test
          </button>
          {hasToken && (
            <button
              type="button"
              onClick={() => void saveConnection(true)}
              className="rounded-lg px-3 py-2 text-sm text-red-700 hover:bg-red-50"
            >
              Remove token
            </button>
          )}
        </div>
        {connection && <p role="status" className="text-sm text-zinc-600">{connection}</p>}
        {status && (
          <ul className="text-xs text-zinc-500">
            <li>Extraction: {status.extraction === "anthropic" ? "Claude" : "offline rules"}</li>
            <li>Decisions: {status.decisions === "jev" ? "Jev" : "offline rules"}</li>
            <li>
              Courses:{" "}
              {status.course_source === "browser"
                ? "live from UW, read in this browser"
                : `${status.course_source} catalog`}{" "}
              · fixtures {status.fixtures ? "on" : "off"}
            </li>
          </ul>
        )}
        <p className="text-xs text-zinc-500">
          The token is stored in this browser's extension storage and only sent to this backend.
        </p>
      </section>

      <section className="mt-4 space-y-3 rounded-xl border border-zinc-200 bg-white p-4">
        <h3 className="font-semibold">Live UW course data (experiment)</h3>
        <p className="text-sm text-zinc-500">
          Checks whether this browser can read UW's public course search. It sends three
          read-only requests to public.enroll.wisc.edu, without cookies, only when you press the
          button. Course searches use live data only when the backend runs with
          COURSE_SOURCE=browser; otherwise they use the offline catalog.
        </p>
        <button
          type="button"
          disabled={probing}
          onClick={() => void testLiveCourses()}
          className="w-full rounded-lg border border-[#C5050C] py-2 text-sm font-semibold text-[#C5050C] hover:bg-red-50 disabled:opacity-50"
        >
          {probing ? "Testing..." : "Test live course API"}
        </button>
        {probeNote && <p role="status" className="text-sm font-medium text-zinc-700">{probeNote}</p>}
        {probeResults.length > 0 && (
          <ul className="space-y-1 text-xs text-zinc-500">
            {probeResults.map((r) => (
              <li key={r.name}>
                <span className="font-semibold">{r.name}</span>
                {r.confirmedShape ? "" : " (guessed request)"}: {r.summary}
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="mt-4 rounded-xl border border-zinc-200 bg-white p-4">
        <h3 className="font-semibold">Calendar integration</h3>
        <p className="mt-2 text-sm text-zinc-500">
          Verified reservations download as .ics files. Calendar sync isn't built yet.
        </p>
      </section>

      <section className="mt-4 rounded-xl border border-zinc-200 bg-white p-4">
        <h3 className="font-semibold">Privacy and security</h3>
        <div className="mt-3 rounded-lg bg-zinc-50 p-3 text-xs leading-relaxed text-zinc-600">
          Jev talks only to the backend above. The CBTF adapter runs only on the saved local
          fixture page; it never opens live UW sites or signs in for you. The only requests to a UW
          site are read-only course lookups on public.enroll.wisc.edu (the test above, and
          course searches when live course data is on), sent without cookies. Demo mode does
          not contact the backend.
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
