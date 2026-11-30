// Typed HTTP client for the Jev UW backend. Used by the side panel and the background worker.
// Adds the bearer token from Settings when one is saved. Error messages are user-facing.

import type {
  ActionResponse,
  AlertOut,
  BackendPreferences,
  BackendStatus,
  Candidate,
  Module,
  Task,
  TaskList,
  WatchOut,
} from "../shared/types";
import type { AdapterCandidate, Confirmation, PageState } from "./adapters/prairietestFixture";
import type { CourseSearchResult } from "./adapters/enrollLive";
import { getBackendConfig } from "./config";
import type { CourseTerm } from "./terms";

export interface ChatRequest {
  message: string;
  module?: Module;
  task_id?: string;
  expected_version?: number;
  course_term?: CourseTerm; // semester selector; a semester named in the message wins
}

export interface ChatResponse {
  outcome: "task" | "clarify_module" | "out_of_scope" | "rephrase";
  reply: string;
  task: Task | null;
  missing: string[];
  choices: Module[];
}

export class ApiError extends Error {
  constructor(
    public readonly status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

const MESSAGES: Record<number, string> = {
  401: "The backend needs a valid API token. Add one in Settings.",
  403: "That needs your explicit confirmation first. Nothing was booked.",
  404: "That task or option could not be found.",
  409: "This task changed. Refresh and try again.",
  422: "The request was invalid. Please rephrase.",
  503: "The scheduling assistant is temporarily unavailable.",
};

export async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const { baseUrl, token } = await getBackendConfig();
  let response: Response;
  try {
    response = await fetch(`${baseUrl}${path}`, {
      ...options,
      signal: options.signal ?? AbortSignal.timeout(30000),
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
        ...options.headers,
      },
    });
  } catch {
    throw new ApiError(0, `Can't reach the backend at ${baseUrl}. Is it running?`);
  }
  if (!response.ok) {
    throw new ApiError(response.status, MESSAGES[response.status] || "The backend request failed.");
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

const post = <T>(path: string, body?: unknown) =>
  request<T>(path, { method: "POST", body: body === undefined ? undefined : JSON.stringify(body) });

export async function checkHealth(): Promise<boolean> {
  try {
    return (await request<{ status: string }>("/health")).status === "ok";
  } catch {
    return false;
  }
}

export const getStatus = () => request<BackendStatus>("/status");
export const sendChat = (body: ChatRequest) => post<ChatResponse>("/chat", body);
export const getTasks = () => request<TaskList>("/tasks");
export const getTask = (id: string) => request<Task>(`/tasks/${encodeURIComponent(id)}`);

const t = (task: Pick<Task, "id">, action: string) =>
  `/tasks/${encodeURIComponent(task.id)}/${action}`;

export const runTask = (task: Task) =>
  post<ActionResponse>(t(task, "run"), { expected_version: task.version });

export const postAdapterResult = (
  task: Task,
  pageState: PageState,
  candidates: AdapterCandidate[],
) =>
  post<ActionResponse>(t(task, "adapter-result"), {
    expected_version: task.version,
    page_state: pageState,
    candidates,
  });

export const postCourseResult = (task: Task, result: CourseSearchResult) =>
  post<ActionResponse>(t(task, "course-result"), {
    expected_version: task.version,
    outcome: result.outcome,
    ...(result.outcome === "found" ? { course: result.course, packages: result.packages } : {}),
  });

export const resumeTask =(task: Task) =>
  post<ActionResponse>(t(task, "resume"), { expected_version: task.version });

export const selectCandidate = (task: Task, candidate: Candidate) =>
  post<ActionResponse>(t(task, "select"), {
    expected_version: task.version,
    candidate_id: candidate.id,
  });

export const unselect = (task: Task) =>
  post<ActionResponse>(t(task, "unselect"), { expected_version: task.version });

export const confirmCandidate = (task: Task, candidate: Candidate) =>
  post<{ confirm_token: string; expires_at: string; candidate_id: string }>(t(task, "confirm"), {
    expected_version: task.version,
    candidate_id: candidate.id,
    confirmed: true,
  });

export const commitCandidate = (taskId: string, candidateId: string, confirmToken: string) =>
  post<ActionResponse>(`/tasks/${encodeURIComponent(taskId)}/commit`, {
    candidate_id: candidateId,
    confirm_token: confirmToken,
  });

export const postBookingResult = (
  task: Task,
  candidateId: string,
  result: { outcome: string; confirmation: Confirmation | null; page_text: string },
) =>
  post<ActionResponse>(t(task, "booking-result"), {
    candidate_id: candidateId,
    outcome: result.outcome,
    confirmation: result.confirmation,
    page_text: result.page_text,
  });

export async function downloadReservationIcs(path: string): Promise<Blob> {
  const { baseUrl, token } = await getBackendConfig();
  const response = await fetch(`${baseUrl}${path}`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
  });
  if (!response.ok) throw new ApiError(response.status, "Couldn't download the calendar file.");
  return response.blob();
}

export const listWatches = () => request<WatchOut[]>("/watches");
export const createWatch = (candidate: Candidate) =>
  post<WatchOut>("/watches", { candidate_id: candidate.id });
export const setWatchActive = (id: string, active: boolean) =>
  request<WatchOut>(`/watches/${encodeURIComponent(id)}`, {
    method: "PATCH",
    body: JSON.stringify({ active }),
  });
export const deleteWatch = (id: string) =>
  request<void>(`/watches/${encodeURIComponent(id)}`, { method: "DELETE" });
export const checkWatchNow = (id: string) =>
  post<WatchOut>(`/watches/${encodeURIComponent(id)}/check`);

export const listAlerts = (pending = false) =>
  request<AlertOut[]>(`/alerts${pending ? "?pending=true" : ""}`);
export const ackAlert = (id: string) => post<AlertOut>(`/alerts/${encodeURIComponent(id)}/ack`);

export const getPreferences = () => request<BackendPreferences>("/preferences");
// Partial update: fields left out keep their saved values.
export const putPreferences = (prefs: Partial<BackendPreferences>) =>
  request<BackendPreferences>("/preferences", { method: "PUT", body: JSON.stringify(prefs) });
