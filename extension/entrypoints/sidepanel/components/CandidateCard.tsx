import type { Candidate } from "../../../shared/types";

interface Props {
  candidate: Candidate;
  index: number;
  disabled: boolean;
  demo?: boolean;
  selectLabel?: string;
  onSelect?: (candidate: Candidate) => void;
  onWatch?: (candidate: Candidate) => void;
  watched?: boolean;
}

function availability(data: Record<string, unknown>): { text: string; tone: string } | null {
  if (data.kind === "course_section") {
    const status = String(data.status);
    if (status === "OPEN") return { text: `${data.open_seats} open`, tone: "bg-green-50 text-green-700" };
    if (status === "WAITLISTED") return { text: "Waitlist", tone: "bg-amber-50 text-amber-800" };
    return { text: "Full", tone: "bg-zinc-100 text-zinc-600" };
  }
  if (data.kind === "cbtf_slot" && typeof data.seats_left === "number") {
    return { text: `${data.seats_left} seats left`, tone: "bg-green-50 text-green-700" };
  }
  return null;
}

export default function CandidateCard({
  candidate,
  index,
  disabled,
  demo = false,
  selectLabel = "Select option",
  onSelect,
  onWatch,
  watched = false,
}: Props) {
  const fit = candidate.fit === null ? null : Math.round(candidate.fit * 100);
  const data = candidate.data;
  const reasons = Array.isArray(data.reasons) ? (data.reasons as string[]) : [];
  const badge = availability(data);
  const bookable = demo ? data.bookable === true : Boolean(onSelect);

  return (
    <article className="rounded-xl border border-zinc-200 bg-white p-4 shadow-sm">
      <div className="mb-3 flex items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-zinc-500">
          Option {index + 1}
        </span>
        <div className="flex gap-1">
          {badge && (
            <span className={`rounded-full px-2 py-1 text-xs font-semibold ${badge.tone}`}>
              {badge.text}
            </span>
          )}
          {index === 0 && fit !== null && data.group !== "alternative" && (
            <span className="rounded-full bg-red-50 px-2 py-1 text-xs font-semibold text-[#C5050C]">
              Best match
            </span>
          )}
        </div>
      </div>

      <h3 className="text-sm font-semibold text-zinc-900">{candidate.label}</h3>
      {data.kind === "course_section" && typeof data.term_name === "string" && data.term_name && (
        <p data-testid="card-term" className="mt-1 text-xs text-zinc-500">
          {data.term_name} · {data.source === "live" ? "live UW data" : "offline fixture data"}
        </p>
      )}
      {typeof data.location === "string" && (
        <p className="mt-1 text-xs text-zinc-500">{data.location}</p>
      )}

      {fit !== null && (
        <div className="mt-3">
          <div className="mb-1 flex justify-between text-xs text-zinc-500">
            <span>
              {demo ? "Example preference fit" : "Preference fit"}
              {data.fit_source === "rules+jev" ? " (rules + Jev)" : ""}
            </span>
            <span>{fit}%</span>
          </div>
          <div className="h-1.5 overflow-hidden rounded-full bg-zinc-100">
            <div className="h-full rounded-full bg-[#C5050C]" style={{ width: `${fit}%` }} />
          </div>
        </div>
      )}

      {reasons.length > 0 && (
        <ul className="mt-2 space-y-0.5 text-xs text-zinc-600">
          {reasons.map((reason) => (
            <li key={reason}>• {reason}</li>
          ))}
        </ul>
      )}

      {bookable && onSelect && (
        <button
          type="button"
          disabled={disabled}
          onClick={() => onSelect(candidate)}
          className="mt-4 w-full rounded-lg border border-[#C5050C] px-3 py-2 text-sm font-semibold text-[#C5050C] transition hover:bg-red-50 disabled:opacity-40"
        >
          {selectLabel}
        </button>
      )}

      {onWatch && data.watchable === true && (
        <button
          type="button"
          disabled={disabled || watched}
          onClick={() => onWatch(candidate)}
          className="mt-3 w-full rounded-lg border border-zinc-300 px-3 py-2 text-sm font-medium text-zinc-700 hover:bg-zinc-50 disabled:opacity-50"
        >
          {watched ? "Watching for a seat" : "Watch for an open seat"}
        </button>
      )}

      {!bookable && !onWatch && (
        <p className="mt-3 text-xs text-zinc-500">
          {data.module === "tickets"
            ? "Example listing only. Jev does not purchase tickets."
            : demo
              ? "Example search result. No booking requested."
              : "Search result. Nothing to book."}
        </p>
      )}
    </article>
  );
}
