// Mirrors the backend's Pydantic models (backend/app/schemas/). Keep in sync with
// shared/schemas/openapi.json, which backend/scripts/export_openapi.py regenerates.

export type Module = "courses" | "uhs" | "cbtf" | "tickets";

export type Kind = "search" | "book" | "watch";

export type TaskStatus =
  | "needs_info"
  | "ready"
  | "searching"
  | "awaiting_login"
  | "candidates"
  | "awaiting_confirm"
  | "executing"
  | "watching"
  | "done"
  | "failed"
  | "handed_off"
  | "cancelled";

export interface Task {
  id: string;
  module: Module;
  kind: Kind;
  status: TaskStatus;
  version: number;
  params: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  selected_candidate_id?: string | null;
  outcome?: Record<string, unknown> | null;
}

export interface TaskList {
  items: Task[];
}

export interface Candidate {
  id: string;
  task_id: string;
  label: string;
  starts_at: string | null;
  ends_at?: string | null;
  data: Record<string, unknown>;
  fit: number | null;
  rank?: number;
}

export interface Handoff {
  reason: string;
  message: string;
  url?: string | null;
  phone?: string | null;
}

export interface AdapterRequest {
  site: "prairietest_fixture";
  op: "search" | "book";
  path: string;
}

/** Live courses: look this up on UW's public course search, in this browser. */
export interface CourseLookupRequest {
  site: "enroll_live";
  op: "search";
  query: string;
  designation: string | null;
  term_code: string;
  term_name: string;
}

export interface WatchOut {
  id: string;
  task_id: string | null;
  module: string;
  title: string;
  term_code: string;
  class_number: number | null;
  status: "active" | "paused" | "triggered";
  last_open_seats: number | null;
  open_seq: number;
  last_checked_at: string | null;
  created_at: string;
}

export interface AlertOut {
  id: string;
  watch_id: string;
  title: string;
  message: string;
  url: string | null;
  created_at: string;
  delivered_at: string | null;
}

export interface ReservationOut {
  id: string;
  task_id: string;
  title: string;
  location: string | null;
  confirmation_code: string;
  starts_at: string;
  ends_at: string | null;
  ics_path: string;
}

export interface ActionResponse {
  task: Task;
  reply: string;
  candidates: Candidate[];
  handoff: Handoff | null;
  adapter: AdapterRequest | CourseLookupRequest | null;
  watch: WatchOut | null;
  reservation: ReservationOut | null;
}

export interface BackendStatus {
  user: string;
  extraction: "offline_rules" | "anthropic";
  decisions: "offline_rules" | "jev";
  course_source: string;
  fixtures: boolean;
  watcher: boolean;
}

export interface BackendPreferences {
  preferred_time: "any" | "morning" | "afternoon" | "evening";
  notification_channel: "browser" | "email" | "both";
  avoid_fridays: boolean;
  course_term: "1272" | "1274" | null; // default semester for course searches
}

// Provisional frontend event contract (demo mode).
export type BackendEvent =
  | { type: "assistant_message"; text: string }
  | { type: "progress"; task_id: string; step: number; note: string }
  | { type: "candidates"; task_id: string; candidates: Candidate[] }
  | { type: "status"; task_id: string; status: TaskStatus }
  | { type: "done"; task_id: string; summary: string };

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  text: string;
}

export type Page = "chat" | "watches" | "settings";

export interface Watch {
  id: string;
  module: Module;
  title: string;
  description: string;
  active: boolean;
}

export interface UserPreferences {
  preferredTime: "morning" | "afternoon" | "evening" | "any";
  notificationChannel: "browser" | "email" | "both";
  calendarLinked: boolean;
}
