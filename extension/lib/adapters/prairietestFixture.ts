// CBTF adapter for the SAVED LOCAL FIXTURE page only (fixtures/prairietest/exam-slots.html).
// UW's CBTF system is unconfirmed, so no live site is supported. The content script that uses
// this module matches only the local backend's /fixtures/prairietest/ URLs.

import { buildSnapshot } from "../harness/snapshot";
import { guardedClick, StepBudget } from "../harness/guard";

export type PageState = "expected_page" | "login_required" | "error" | "unexpected";

export interface AdapterCandidate {
  external_id: string;
  label: string;
  course: string;
  exam: string | null;
  starts_at: string;
  ends_at: string | null;
  location: string | null;
  seats_left: number | null;
}

export interface Confirmation {
  confirmation_code: string;
  course: string;
  exam: string | null;
  starts_at: string;
  ends_at: string | null;
  location: string | null;
}

export interface BookResult {
  outcome: "confirmed" | "not_confirmed" | "error";
  confirmation: Confirmation | null;
  page_text: string;
  error?: string;
}

const FIXTURE_META = "prairietest-exam-slots-v1";

export function detectPageState(doc: Document): PageState {
  const text = (doc.body?.textContent ?? "").toLowerCase();
  const signInPrompt = /\b(sign|log) in\b/.test(text) && !doc.querySelector("tr.slot");
  if (doc.querySelector("input[type=password]") || signInPrompt) {
    return "login_required";
  }
  if (/something went wrong|error \d{3}/.test(text)) return "error";
  const meta = doc.querySelector('meta[name="jev-fixture"]')?.getAttribute("content");
  if (meta === FIXTURE_META && doc.querySelector("tr.slot")) return "expected_page";
  return "unexpected";
}

export function extractSlots(doc: Document): AdapterCandidate[] {
  const out: AdapterCandidate[] = [];
  doc.querySelectorAll<HTMLElement>("section.exam").forEach((exam) => {
    exam.querySelectorAll<HTMLElement>("tr.slot").forEach((row) => {
      const { slotId, start, end, location, seats } = row.dataset;
      if (!slotId || !start) return;
      out.push({
        external_id: slotId,
        label: (row.querySelector(".when")?.textContent ?? "").trim(),
        course: exam.dataset.course ?? "",
        exam: exam.dataset.exam ?? null,
        starts_at: start,
        ends_at: end ?? null,
        location: location ?? null,
        seats_left: seats !== undefined ? Number(seats) : null,
      });
    });
  });
  return out;
}

export function search(doc: Document): { pageState: PageState; candidates: AdapterCandidate[] } {
  const pageState = detectPageState(doc);
  return { pageState, candidates: pageState === "expected_page" ? extractSlots(doc) : [] };
}

function readConfirmation(doc: Document, row: HTMLElement): Confirmation | null {
  const panel = doc.getElementById("reservation-confirmed");
  if (!panel || panel.hidden) return null;
  const when = doc.getElementById("conf-when");
  const exam = row.closest<HTMLElement>("section.exam");
  const code = doc.getElementById("conf-code")?.textContent?.trim() ?? "";
  if (!code || !when?.dataset.start) return null;
  return {
    confirmation_code: code,
    course: exam?.dataset.course ?? "",
    exam: exam?.dataset.exam ?? null,
    starts_at: when.dataset.start,
    ends_at: when.dataset.end || null,
    location: doc.getElementById("conf-location")?.textContent?.trim() || null,
  };
}

async function waitFor<T>(probe: () => T | null, timeoutMs: number, intervalMs = 50): Promise<T | null> {
  const deadline = Date.now() + timeoutMs;
  for (;;) {
    const value = probe();
    if (value) return value;
    if (Date.now() > deadline) return null;
    await new Promise((resolve) => setTimeout(resolve, intervalMs));
  }
}

/**
 * Reserve `slotId`. `authorize` must ask the backend to consume the confirm token
 * (POST /tasks/{id}/commit); the Reserve button is only clicked if it resolves true.
 */
export async function book(
  doc: Document,
  slotId: string,
  authorize: () => Promise<boolean>,
  { timeoutMs = 5000, budget = new StepBudget() } = {},
): Promise<BookResult> {
  const snapshotText = () => buildSnapshot(doc).text;
  if (detectPageState(doc) !== "expected_page") {
    return { outcome: "error", confirmation: null, page_text: snapshotText(), error: "unexpected_page" };
  }
  const row = Array.from(doc.querySelectorAll<HTMLElement>("tr.slot")).find(
    (r) => r.dataset.slotId === slotId,
  );
  const button = row?.querySelector<HTMLButtonElement>("form.reserve button[type=submit]");
  if (!row || !button) {
    return { outcome: "error", confirmation: null, page_text: snapshotText(), error: "slot_not_found" };
  }
  if (button.disabled) {
    return { outcome: "not_confirmed", confirmation: null, page_text: snapshotText(), error: "slot_full" };
  }
  await guardedClick(button, budget, authorize);
  const confirmation = await waitFor(() => readConfirmation(doc, row), timeoutMs);
  return {
    outcome: confirmation ? "confirmed" : "not_confirmed",
    confirmation,
    page_text: snapshotText(),
  };
}
