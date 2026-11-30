import { useEffect, useRef, useState } from "react";
import type {
  ActionResponse,
  BackendEvent,
  BackendStatus,
  Candidate,
  ChatMessage,
  Handoff,
  Module,
  Page,
  ReservationOut,
  Task,
  TaskStatus,
} from "../../shared/types";

import CandidateCard from "./components/CandidateCard";
import ConfirmDialog from "./components/ConfirmDialog";
import WatchesPage from "./pages/WatchesPage";
import SettingsPage from "./pages/SettingsPage";
import { mockSearch, mockBook } from "./mockBackend";
import { useBackendChat } from "./hooks/useBackendChat";
import {
  confirmCandidate,
  createWatch,
  downloadReservationIcs,
  getPreferences,
  getStatus,
  postAdapterResult,
  postBookingResult,
  postCourseResult,
  putPreferences,
  resumeTask,
  runTask,
  selectCandidate as apiSelect,
  unselect,
} from "./apiClient";
import type { AdapterResponse, BookResponse, SearchResponse } from "../../lib/messages";
import { searchCourse, type CourseSearchRequest } from "../../lib/adapters/enrollLive";
import { ENROLL_ORIGIN } from "../../lib/adapters/enrollProbe";
import { ensureHostPermission } from "../../lib/config";
import {
  COURSE_TERMS,
  defaultCourseTerm,
  isCourseTerm,
  termName,
  type CourseTerm,
} from "../../lib/terms";

type Mode = "demo" | "live";
const MODE_KEY = "jev-mode";
const TERM_KEY = "jev-course-term";

function loadLocalTerm(): CourseTerm | null {
  try {
    const saved = localStorage.getItem(TERM_KEY);
    return isCourseTerm(saved) ? saved : null;
  } catch {
    return null;
  }
}
const SHOWN_RESULTS = 3;

const quickActions = [
  {
    icon: "01",
    title: "Find a course",
    description: "Open sections, ranked for you",
    prompt: "Find open sections of CS 354",
  },
  {
    icon: "02",
    title: "Book an exam",
    description: "CBTF slots (saved fixture page)",
    prompt: "Book my CS 354 midterm 1 at the CBTF on Dec 3, 2026 after 2pm",
  },
  {
    icon: "03",
    title: "Watch a section",
    description: "Get alerted when a seat opens",
    prompt: "Watch CS 577 lecture 001 for an open seat",
  },
  {
    icon: "04",
    title: "UHS or tickets",
    description: "Get the right next step",
    prompt: "Find a UHS appointment",
  },
];

function loadMode(): Mode {
  try {
    return localStorage.getItem(MODE_KEY) === "demo" ? "demo" : "live";
  } catch {
    return "live";
  }
}

async function sendToBackground<T>(message: unknown): Promise<T> {
  const response = (await browser.runtime.sendMessage(message)) as AdapterResponse<T> | undefined;
  if (!response) throw new Error("The extension background didn't respond.");
  if (!response.ok) throw new Error(response.error);
  return response.result;
}

export default function App() {
  const [page, setPage] = useState<Page>("chat");
  const [mode, setModeState] = useState<Mode>(loadMode);
  const [connected, setConnected] = useState(false);
  const [backendStatus, setBackendStatus] = useState<BackendStatus | null>(null);
  const backend = useBackendChat();

  function setMode(next: Mode) {
    setModeState(next);
    try {
      localStorage.setItem(MODE_KEY, next);
    } catch {
      /* per-panel convenience only */
    }
  }

  useEffect(() => {
    if (mode !== "live") {
      setConnected(false);
      return;
    }
    let active = true;
    async function check() {
      try {
        const status = await getStatus();
        if (active) {
          setConnected(true);
          setBackendStatus(status);
        }
      } catch {
        if (active) {
          setConnected(false);
          setBackendStatus(null);
        }
      }
    }
    void check();
    const timer = setInterval(check, 15000);
    return () => {
      active = false;
      clearInterval(timer);
    };
  }, [mode]);

  // Course-search semester: the user's choice (backend preference, then this panel's copy),
  // else the term the backend's course data covers. Sent explicitly with every chat request.
  const [courseTerm, setCourseTerm] = useState<CourseTerm | null>(loadLocalTerm);
  const termSynced = useRef(false);

  useEffect(() => {
    if (mode !== "live" || !backendStatus || termSynced.current) return;
    termSynced.current = true;
    getPreferences()
      .then((prefs) => setCourseTerm(defaultCourseTerm(prefs.course_term ?? loadLocalTerm(), backendStatus.course_source)))
      .catch(() => setCourseTerm((t) => t ?? defaultCourseTerm(null, backendStatus.course_source)));
  }, [mode, backendStatus]);

  function chooseCourseTerm(next: CourseTerm) {
    setCourseTerm(next);
    try {
      localStorage.setItem(TERM_KEY, next);
    } catch {
      /* the backend preference below is the durable copy */
    }
    putPreferences({ course_term: next }).catch(() =>
      setError("Couldn't save the semester on the backend; it still applies in this panel."),
    );
  }

  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [input, setInput] = useState("");
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [showAll, setShowAll] = useState(false);
  const [selected, setSelected] = useState<Candidate | null>(null);
  const [status, setStatus] = useState<TaskStatus | null>(null);
  const [handoff, setHandoff] = useState<Handoff | null>(null);
  const [reservation, setReservation] = useState<ReservationOut | null>(null);
  const [watched, setWatched] = useState<Set<string>>(new Set());
  const [retry, setRetry] = useState<(() => Promise<void>) | null>(null);
  const [progress, setProgress] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const operationLock = useRef(false);
  const bottomRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (messages.length === 0) return;
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages, candidates, progress, page, handoff, reservation]);

  function addMessage(role: ChatMessage["role"], text: string) {
    setMessages((previous) => [...previous, { id: crypto.randomUUID(), role, text }]);
  }

  function handleEvent(event: BackendEvent) {
    switch (event.type) {
      case "assistant_message":
        addMessage("assistant", event.text);
        break;
      case "progress":
        setProgress(event.note);
        break;
      case "candidates":
        setCandidates(event.candidates);
        setProgress("");
        break;
      case "status":
        setStatus(event.status);
        break;
      case "done":
        addMessage("assistant", event.summary);
        setCandidates([]);
        setProgress("");
        break;
    }
  }

  /** Run one guarded operation: one at a time, errors shown inline, optional retry. */
  async function guarded(work: () => Promise<void>, retryable = false) {
    if (operationLock.current) return;
    operationLock.current = true;
    setBusy(true);
    setError("");
    setRetry(null);
    try {
      await work();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Request failed.");
      if (retryable) setRetry(() => work);
    } finally {
      operationLock.current = false;
      setBusy(false);
      setProgress("");
    }
  }

  function applyTask(task: Task) {
    backend.setTask(task);
    setStatus(task.status);
  }

  /** Apply a backend action response, then follow it (an adapter run, if requested). */
  async function applyAction(response: ActionResponse): Promise<void> {
    applyTask(response.task);
    addMessage("assistant", response.reply);
    if (response.candidates.length > 0 || response.task.status !== "executing") {
      setCandidates(response.candidates);
      setShowAll(false);
    }
    if (response.handoff) setHandoff(response.handoff);
    if (response.reservation) setReservation(response.reservation);
    if (response.watch) setWatched((w) => new Set(w).add(response.watch!.id));
    const adapter = response.adapter;
    if (adapter?.site === "enroll_live") {
      await runCourseSearch(response.task, {
        query: adapter.query,
        designation: adapter.designation,
        termCode: adapter.term_code,
      });
    } else if (adapter?.op === "search") {
      await runAdapterSearch(response.task, adapter.path);
    }
  }

  /** Live courses: read UW's public course search from this browser, then let the backend rank. */
  async function runCourseSearch(task: Task, request: CourseSearchRequest) {
    // Retry is a click, so Chrome will show the permission prompt from it.
    if (!(await ensureHostPermission(ENROLL_ORIGIN))) {
      setRetry(() => () => runCourseSearch(task, request));
      throw new Error(
        "Jev needs your permission to read public.enroll.wisc.edu. Press Retry and allow it.",
      );
    }
    setProgress(`Searching UW's course search for ${request.query}...`);
    const result = await searchCourse(request);
    if (result.outcome === "found") {
      setProgress(`Found ${result.packages.length} sections. Ranking...`);
    }
    await applyAction(await postCourseResult(task, result));
  }

  async function runAdapterSearch(task: Task, path: string) {
    setProgress("Opening the exam page (saved local fixture)...");
    let result: SearchResponse;
    try {
      result = await sendToBackground<SearchResponse>({ type: "adapter:search", path });
    } catch (err) {
      setRetry(() => () => runAdapterSearch(task, path));
      throw err;
    }
    setProgress(`Found ${result.candidates.length} sessions on the page. Ranking...`);
    await applyAction(await postAdapterResult(task, result.pageState, result.candidates));
  }

  function resetResults() {
    setCandidates([]);
    setHandoff(null);
    setReservation(null);
    setSelected(null);
    setShowAll(false);
  }

  async function sendMessage() {
    const text = input.trim();
    if (!text || operationLock.current || selected || (mode === "live" && backend.choices.length > 0))
      return;

    setInput("");
    resetResults();
    // Do not retain raw health-related requests in chat history.
    const healthRelated = /uhs|appointment|doctor|health|sick|counsel|vaccin/i.test(text);
    addMessage("user", healthRelated ? "UHS scheduling request" : text);

    await guarded(async () => {
      if (mode === "demo") {
        await mockSearch(text, handleEvent);
        return;
      }
      const response = await backend.submit(text, undefined, courseTerm ?? undefined);
      addMessage("assistant", response.reply);
      setStatus(response.task?.status ?? null);
      if (response.task?.status === "ready") {
        setProgress("Working on it...");
        await applyAction(await runTask(response.task));
      }
    });
  }

  async function clarifyModule(module: Module) {
    await guarded(async () => {
      const response = await backend.chooseModule(module, courseTerm ?? undefined);
      addMessage("assistant", response.reply);
      setStatus(response.task?.status ?? null);
      if (response.task?.status === "ready") await applyAction(await runTask(response.task));
    });
  }

  function selectCandidate(candidate: Candidate) {
    if (operationLock.current) return;
    if (mode === "demo") {
      if (candidate.data.bookable !== true) return;
      setSelected(candidate);
      setStatus("awaiting_confirm");
      return;
    }
    const task = backend.task;
    if (!task) return;
    void guarded(async () => {
      const response = await apiSelect(task, candidate);
      await applyAction(response);
      if (response.task.status === "awaiting_confirm") setSelected(candidate);
    });
  }

  async function cancelSelection() {
    setSelected(null);
    if (mode === "demo") {
      setStatus("candidates");
      return;
    }
    const task = backend.task;
    if (task?.status === "awaiting_confirm") await guarded(async () => applyAction(await unselect(task)));
  }

  async function confirmBooking() {
    if (!selected || operationLock.current) return;
    const candidate = selected;
    setSelected(null);

    if (mode === "demo") {
      await guarded(async () => mockBook(candidate, true, handleEvent));
      return;
    }
    const task = backend.task;
    if (!task) return;
    await guarded(async () => {
      // 1. Explicit confirmation -> one-time token bound to this user, task and candidate.
      const { confirm_token } = await confirmCandidate(task, candidate);
      setProgress(`Reserving ${candidate.label} on the fixture page...`);
      // 2. The content script asks the backend to consume the token before it clicks Reserve.
      const result = await sendToBackground<BookResponse>({
        type: "adapter:book",
        path: "/fixtures/prairietest/exam-slots.html",
        taskId: task.id,
        candidateId: candidate.id,
        slotId: String(candidate.data.slot_id),
        confirmToken: confirm_token,
      });
      if (result.error === "commit_unauthorized") {
        throw new Error("The backend refused the reservation: confirmation is required. Nothing was booked.");
      }
      // 3. The backend verifies the confirmation page against the confirmed candidate.
      setProgress("Verifying the reservation...");
      const executing = { ...task, status: "executing" as const, version: task.version + 1 };
      await applyAction(await postBookingResult(executing, candidate.id, result));
    });
  }

  async function watchCandidate(candidate: Candidate) {
    await guarded(async () => {
      const watch = await createWatch(candidate);
      setWatched((w) => new Set(w).add(candidate.id).add(watch.id));
      addMessage(
        "assistant",
        `Watching ${watch.title}. You'll get one alert when a seat opens; manage it on the Watches tab.`,
      );
    });
  }

  async function continueAfterLogin() {
    const task = backend.task;
    if (!task) return;
    await guarded(async () => applyAction(await resumeTask(task)), true);
  }

  async function saveIcs(path: string) {
    await guarded(async () => {
      const blob = await downloadReservationIcs(path);
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "reservation.ics";
      link.click();
      URL.revokeObjectURL(url);
    });
  }

  function resetChat() {
    if (operationLock.current || selected) return;
    backend.reset();
    setMessages([]);
    resetResults();
    setInput("");
    setStatus(null);
    setProgress("");
    setError("");
    setRetry(null);
  }

  const task = backend.task;
  const canSelect = mode === "demo" ? status === "candidates" : task?.status === "candidates";
  const selectLabel =
    task?.module === "courses" ? "Choose this section" : mode === "live" ? "Reserve this session" : "Select option";
  const results = candidates.filter((c) => c.data.group !== "alternative");
  const alternatives = candidates.filter((c) => c.data.group === "alternative");
  const visibleResults = showAll ? results : results.slice(0, SHOWN_RESULTS);

  function card(candidate: Candidate, index: number) {
    const watchable = mode === "live" && candidate.data.watchable === true;
    return (
      <CandidateCard
        key={candidate.id}
        candidate={candidate}
        index={index}
        demo={mode === "demo"}
        disabled={busy}
        selectLabel={selectLabel}
        onSelect={canSelect && (mode === "demo" || candidate.data.group !== "alternative") ? selectCandidate : undefined}
        onWatch={watchable ? (c) => void watchCandidate(c) : undefined}
        watched={watched.has(candidate.id)}
      />
    );
  }

  return (
    <div className="flex h-dvh flex-col bg-[#fafafa] text-zinc-900">
      <header className="flex items-center gap-3 border-b border-zinc-200 bg-white px-4 py-4">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[#C5050C] text-xl font-bold text-white">
          J
        </div>

        <div className="flex-1">
          <h1 className="text-xl font-bold tracking-tight">jev.</h1>
          <p className="text-xs text-zinc-500">
            {mode === "demo"
              ? "Demo: simulated results"
              : connected
                ? `Connected · ${backendStatus?.decisions === "jev" ? "Jev decisions" : "offline rules"}`
                : "Backend offline"}
          </p>
        </div>

        <button
          type="button"
          onClick={() => {
            if (!busy && !selected) {
              resetChat();
              setMode(mode === "live" ? "demo" : "live");
            }
          }}
          title="Switch between the live backend and the simulated demo"
          className={`rounded-full px-2 py-1 text-xs ${
            mode === "live"
              ? connected
                ? "bg-green-50 text-green-700"
                : "bg-amber-50 text-amber-800"
              : "bg-zinc-100 text-zinc-600"
          }`}
        >
          {mode === "live" ? "Live" : "Demo"}
        </button>
      </header>

      <nav aria-label="Main navigation" className="flex border-b border-zinc-200 bg-white">
        {(["chat", "watches", "settings"] as Page[]).map((item) => (
          <button
            key={item}
            type="button"
            aria-current={page === item ? "page" : undefined}
            onClick={() => setPage(item)}
            className={`flex-1 border-b-2 py-3 text-sm font-medium capitalize transition ${
              page === item
                ? "border-[#C5050C] text-[#C5050C]"
                : "border-transparent text-zinc-500 hover:text-zinc-900"
            }`}
          >
            {item}
          </button>
        ))}
      </nav>

      {page === "chat" ? (
        <>
          <main className="min-h-0 flex-1 overflow-y-auto p-4">
            {messages.length === 0 ? (
              <div className="py-6">
                <div className="mb-6 text-center">
                  <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-red-50 text-2xl font-bold text-[#C5050C]">
                    J
                  </div>
                  <h2 className="text-2xl font-bold tracking-tight">What can I schedule for you?</h2>
                  <p className="mt-2 text-sm leading-relaxed text-zinc-500">
                    Less time scheduling. More time being a Badger.
                  </p>
                  {mode === "live" && !connected && (
                    <p role="alert" className="mt-3 rounded-lg bg-amber-50 p-2 text-xs text-amber-900">
                      Can't reach the backend. Start it with ./scripts/start-demo.sh, or check
                      Settings.
                    </p>
                  )}
                </div>

                <div className="grid grid-cols-2 gap-3">
                  {quickActions.map((action) => (
                    <button
                      key={action.title}
                      type="button"
                      onClick={() => {
                        setInput(action.prompt);
                        inputRef.current?.focus();
                      }}
                      className="rounded-xl border border-zinc-200 bg-white p-3 text-left shadow-sm transition hover:border-[#C5050C] hover:bg-red-50"
                    >
                      <span className="text-xs font-bold text-[#C5050C]">{action.icon}</span>
                      <h3 className="mt-2 text-sm font-semibold">{action.title}</h3>
                      <p className="mt-1 text-xs leading-relaxed text-zinc-500">{action.description}</p>
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="space-y-4">
                <div className="flex justify-end">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={resetChat}
                    className="text-xs text-zinc-500 hover:text-[#C5050C] disabled:opacity-40"
                  >
                    + New chat
                  </button>
                </div>

                {messages.map((message) => (
                  <div
                    key={message.id}
                    className={`flex ${message.role === "user" ? "justify-end" : "justify-start"}`}
                  >
                    <div
                      data-role={message.role}
                      className={`max-w-[90%] whitespace-pre-wrap break-words rounded-2xl px-4 py-3 text-sm leading-relaxed ${
                        message.role === "user"
                          ? "rounded-br-sm bg-[#C5050C] text-white"
                          : "rounded-bl-sm border border-zinc-200 bg-white"
                      }`}
                    >
                      {message.text}
                    </div>
                  </div>
                ))}

                {busy && (
                  <div role="status" className="flex items-center gap-2 text-xs text-zinc-500">
                    <span className="h-4 w-4 animate-spin rounded-full border-2 border-zinc-200 border-t-[#C5050C]" />
                    {progress || "Working on your request..."}
                  </div>
                )}

                {mode === "live" && backend.choices.length > 0 && (
                  <section className="space-y-2 rounded-xl border border-zinc-200 bg-white p-3">
                    <p className="text-sm font-semibold">Choose a scheduling category</p>
                    {backend.choices.map((module) => (
                      <button
                        key={module}
                        disabled={busy}
                        onClick={() => void clarifyModule(module)}
                        className="block w-full rounded-lg border border-zinc-200 p-2 text-sm uppercase hover:bg-red-50 disabled:opacity-40"
                      >
                        {module}
                      </button>
                    ))}
                  </section>
                )}

                {mode === "live" && task && (
                  <section aria-label="Current task" className="rounded-xl border border-zinc-200 bg-white p-3">
                    <p className="text-xs font-semibold uppercase text-zinc-500">Current task</p>
                    <p className="mt-2 text-sm font-semibold capitalize">
                      {task.module} - {task.kind}
                    </p>
                    <p data-testid="task-status" className="mt-1 text-xs text-zinc-500">
                      Status: {task.status.replaceAll("_", " ")}
                    </p>
                    {task.module === "courses" && typeof task.params.term === "string" && (
                      <p data-testid="task-term" className="mt-1 text-xs text-zinc-500">
                        Semester: {task.params.term}
                      </p>
                    )}
                    {task.status === "awaiting_login" && (
                      <div className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900">
                        Sign in on the exam-scheduling tab with your NetID and Duo. Never enter your
                        password into Jev.
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void continueAfterLogin()}
                          className="mt-2 block w-full rounded-lg bg-amber-600 py-2 text-white disabled:opacity-40"
                        >
                          I've signed in - continue
                        </button>
                      </div>
                    )}
                  </section>
                )}

                {handoff && (
                  <section aria-label="Next step" className="rounded-xl border border-amber-200 bg-amber-50 p-3 text-sm text-amber-950">
                    <p className="font-semibold">Your next step</p>
                    <p className="mt-1">{handoff.message}</p>
                    {handoff.phone && <p className="mt-2 font-semibold">Call {handoff.phone}</p>}
                    {handoff.url && (
                      <a
                        href={handoff.url}
                        target="_blank"
                        rel="noreferrer"
                        className="mt-2 inline-block font-semibold text-[#C5050C] underline"
                      >
                        Open {new URL(handoff.url).hostname}
                      </a>
                    )}
                  </section>
                )}

                {reservation && (
                  <section aria-label="Reservation" className="rounded-xl border border-green-200 bg-green-50 p-3 text-sm text-green-900">
                    <p className="font-semibold">Reserved and verified (fixture)</p>
                    <p className="mt-1">{reservation.title}</p>
                    <p>{new Date(reservation.starts_at).toLocaleString()}</p>
                    {reservation.location && <p>{reservation.location}</p>}
                    <p className="mt-1">
                      Confirmation <span data-testid="confirmation-code">{reservation.confirmation_code}</span>
                    </p>
                    <button
                      type="button"
                      onClick={() => void saveIcs(reservation.ics_path)}
                      className="mt-2 rounded-lg border border-green-300 px-3 py-1 text-xs font-semibold hover:bg-green-100"
                    >
                      Add to calendar (.ics)
                    </button>
                  </section>
                )}

                {results.length > 0 && (
                  <section aria-label="Suggested options" className="space-y-3">
                    <h2 className="text-xs font-semibold uppercase tracking-wide text-zinc-500">
                      Suggested options
                    </h2>
                    {visibleResults.map((candidate, index) => card(candidate, index))}
                    {results.length > SHOWN_RESULTS && (
                      <button
                        type="button"
                        onClick={() => setShowAll((v) => !v)}
                        className="w-full text-xs font-semibold text-[#C5050C]"
                      >
                        {showAll ? "Show fewer" : `Show ${results.length - SHOWN_RESULTS} more`}
                      </button>
                    )}
                  </section>
                )}

                {alternatives.length > 0 && (
                  <section aria-label="Full sections" className="space-y-3">
                    <h2 className="text-xs font-semibold uppercase tracking-wide text-zinc-500">
                      Full right now - watch for a seat
                    </h2>
                    {alternatives.map((candidate, index) => card(candidate, results.length + index))}
                  </section>
                )}

                {error && (
                  <div role="alert" className="rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-700">
                    {error}
                    {retry && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void guarded(retry, true)}
                        className="ml-2 font-semibold underline"
                      >
                        Retry
                      </button>
                    )}
                  </div>
                )}

                {status === "done" && !reservation && (
                  <div className="rounded-lg bg-green-50 p-3 text-xs font-medium text-green-700">
                    {mode === "demo" ? "Demo task completed." : "Task completed."}
                  </div>
                )}
              </div>
            )}

            <div ref={bottomRef} />
          </main>

          <footer className="border-t border-zinc-200 bg-white p-3">
            {mode === "live" && courseTerm && (
              <div className="mb-2 flex items-center justify-between gap-2 text-xs text-zinc-600">
                <label htmlFor="course-term" className="font-medium">
                  Course semester
                  {backendStatus?.course_source === "fixture" && (
                    <span className="ml-1 font-normal text-zinc-400">(offline catalog: Spring 2027 only)</span>
                  )}
                </label>
                <select
                  id="course-term"
                  value={courseTerm}
                  disabled={busy}
                  onChange={(event) => {
                    if (isCourseTerm(event.target.value)) chooseCourseTerm(event.target.value);
                  }}
                  title={`Course searches use ${termName(courseTerm)} unless your message names a semester`}
                  className="rounded-lg border border-zinc-200 bg-white px-2 py-1 text-xs font-medium text-zinc-800"
                >
                  {COURSE_TERMS.map((term) => (
                    <option key={term.code} value={term.code}>
                      {term.name}
                    </option>
                  ))}
                </select>
              </div>
            )}
            <form
              onSubmit={(event) => {
                event.preventDefault();
                void sendMessage();
              }}
              className="flex items-center gap-2 rounded-xl border border-zinc-200 bg-zinc-50 p-2 focus-within:border-[#C5050C]"
            >
              <input
                ref={inputRef}
                aria-label="Message Jev"
                value={input}
                maxLength={2000}
                onChange={(event) => setInput(event.target.value)}
                placeholder="Ask Jev to schedule something..."
                className="min-w-0 flex-1 bg-transparent px-2 text-sm outline-none"
                disabled={busy}
              />
              <button
                type="submit"
                aria-label="Send message"
                disabled={busy || !input.trim() || (mode === "live" && backend.choices.length > 0)}
                className="rounded-lg bg-[#C5050C] px-3 py-2 text-sm font-bold text-white hover:bg-red-800 disabled:opacity-40"
              >
                Send
              </button>
            </form>
            <p className="mt-2 text-center text-[10px] text-zinc-500">
              Nothing is booked without your confirmation.
            </p>
          </footer>
        </>
      ) : page === "watches" ? (
        <WatchesPage mode={mode} />
      ) : (
        <SettingsPage mode={mode} onConnectionChange={() => setConnected(false)} />
      )}

      {selected && (
        <ConfirmDialog
          candidate={selected}
          demo={mode === "demo"}
          onConfirm={() => void confirmBooking()}
          onCancel={() => void cancelSelection()}
        />
      )}
    </div>
  );
}
