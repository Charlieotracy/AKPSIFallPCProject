// Spike: can this extension read UW's public course API from the user's own browser?
//
// The backend can't (CloudFront returns 403 to server clients, docs/course-api.md). This sends
// three read-only requests, only when the user presses the button in Settings, and reports what
// came back. Nothing is stored or sent to the backend.
//
// The packages URL is confirmed by captured data. The terms URL and the search request body were
// never captured by the team: they are best guesses, and a 4xx on those two only means the guess
// was wrong, not that the API is blocked.

export const ENROLL_ORIGIN = "https://public.enroll.wisc.edu";

// E C E 230, the course in the team's captured fixtures (term 1272).
const SAMPLE = { termCode: "1272", subjectCode: "320", courseId: "006287", query: "E C E 230" };

export interface ProbeResult {
  name: "packages" | "terms" | "search";
  confirmedShape: boolean; // false = the request itself is a guess
  url: string;
  status: number | null; // null = no HTTP response (network error, blocked, timeout)
  ok: boolean;
  summary: string;
}

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;

function describe(name: ProbeResult["name"], body: unknown): string {
  if (name === "packages" && Array.isArray(body)) {
    const open = body.filter(
      (p) => (p as { packageEnrollmentStatus?: { availableSeats?: number } })
        ?.packageEnrollmentStatus?.availableSeats,
    ).length;
    return `${body.length} packages, ${open} with open seats`;
  }
  if (name === "search" && body && typeof body === "object" && "hits" in body) {
    const hits = (body as { hits?: unknown[] }).hits ?? [];
    const first = hits[0] as { courseDesignation?: string; termCode?: string } | undefined;
    return first
      ? `${hits.length} hits; first: ${first.courseDesignation} (term ${first.termCode})`
      : "0 hits";
  }
  if (name === "terms" && body && typeof body === "object") {
    const terms = (body as { terms?: { termCode?: string; longDescription?: string }[] }).terms;
    if (Array.isArray(terms)) {
      return `terms: ${terms.map((t) => `${t.termCode} ${t.longDescription ?? ""}`.trim()).join(", ")}`;
    }
    return `JSON with keys: ${Object.keys(body).slice(0, 8).join(", ")}`;
  }
  return "JSON in an unexpected shape";
}

async function probe(
  fetchImpl: FetchLike,
  name: ProbeResult["name"],
  confirmedShape: boolean,
  path: string,
  init?: RequestInit,
): Promise<ProbeResult> {
  const url = `${ENROLL_ORIGIN}${path}`;
  try {
    const response = await fetchImpl(url, {
      ...init,
      headers: { Accept: "application/json", ...(init?.headers ?? {}) },
      credentials: "omit",
      signal: AbortSignal.timeout(15000),
    });
    if (!response.ok) {
      return { name, confirmedShape, url, status: response.status, ok: false, summary: `HTTP ${response.status}` };
    }
    let summary: string;
    try {
      summary = describe(name, await response.json());
    } catch {
      summary = "200, but the body was not JSON";
    }
    return { name, confirmedShape, url, status: response.status, ok: true, summary };
  } catch (error) {
    const summary = error instanceof Error ? `${error.name}: ${error.message}` : "request failed";
    return { name, confirmedShape, url, status: null, ok: false, summary };
  }
}

export async function probeEnrollApi(fetchImpl: FetchLike = fetch): Promise<ProbeResult[]> {
  const results: ProbeResult[] = [];
  results.push(
    await probe(
      fetchImpl,
      "packages",
      true,
      `/api/search/v2/enrollmentPackages/${SAMPLE.termCode}/${SAMPLE.subjectCode}/${SAMPLE.courseId}`,
    ),
  );
  results.push(await probe(fetchImpl, "terms", false, "/api/search/v2/aggregate"));
  results.push(
    await probe(fetchImpl, "search", false, "/api/search/v2", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        selectedTerm: SAMPLE.termCode,
        queryString: SAMPLE.query,
        filters: [],
        page: 1,
        pageSize: 10,
        sortOrder: "SCORE",
      }),
    }),
  );
  return results;
}

/** One-line verdict for the gate in the plan: reachable, blocked, or unclear. */
export function probeVerdict(results: ProbeResult[]): string {
  const packages = results.find((r) => r.name === "packages");
  if (packages?.ok) return "Reachable: the extension can read live course data from this browser.";
  if (results.some((r) => r.ok)) {
    return "Reachable, but the sample course wasn't found (the sample term is probably over).";
  }
  if (results.every((r) => r.status === 403)) {
    return "Blocked: UW returned 403 to the extension too.";
  }
  if (results.every((r) => r.status === null)) {
    return "No response: the request never reached UW (permission missing or offline).";
  }
  if (packages && packages.status !== 403 && packages.status !== null) {
    return `Reachable (not blocked), but the sample request got HTTP ${packages.status}.`;
  }
  return "Unclear: see the individual results.";
}
