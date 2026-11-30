// Live course lookup, run in the user's browser because UW blocks server clients
// (docs/course-api.md). Read-only, no cookies: one search request, one packages request.
//
// Only the fields the backend ranks on leave the browser: seats, section names and meeting
// times. Instructor names, rooms and everything else in UW's response are dropped here.

import { ENROLL_ORIGIN } from "./enrollProbe";

export interface CourseSearchRequest {
  query: string; // "COMP SCI 354", or keywords
  designation: string | null; // set when the user named a course number; must match exactly
  termCode: string;
}

export interface LiveCourse {
  term_code: string;
  subject_code: string;
  course_id: string;
  designation: string;
  title: string;
}

export interface LivePackage {
  termCode: string;
  subjectCode: string;
  courseId: string;
  enrollmentClassNumber: number;
  packageEnrollmentStatus: {
    status: string | null;
    availableSeats: number | null;
    waitlistTotal: number | null;
  };
  enrollmentPackageUniqueId: { packageId: string | null };
  sections: {
    type: string;
    sectionNumber: string;
    classMeetings: {
      meetingType: string | null;
      meetingTimeStart: number | null;
      meetingTimeEnd: number | null;
      meetingDaysList: string[];
    }[];
  }[];
}

export type CourseSearchResult =
  | { outcome: "found"; course: LiveCourse; packages: LivePackage[] }
  | { outcome: "not_found" }
  | { outcome: "error"; detail: string };

type FetchLike = (input: string, init?: RequestInit) => Promise<Response>;
type Json = Record<string, unknown>;

const MAX_PACKAGES = 500; // the backend's limit

// The shape the site sends (captured from a real search). The inside of `has_child` was not
// captured, so it is a best guess; searchHits() retries without it if UW rejects it.
const PUBLISHED_PACKAGES_FILTER = [
  {
    has_child: {
      type: "enrollmentPackage",
      query: {
        bool: {
          must: [
            { match: { "packageEnrollmentStatus.status": "OPEN WAITLISTED CLOSED" } },
            { match: { published: true } },
          ],
        },
      },
    },
  },
];

const norm = (value: unknown) => String(value ?? "").replace(/\s+/g, " ").trim().toUpperCase();
const num = (value: unknown) => (typeof value === "number" && Number.isFinite(value) ? value : null);
const str = (value: unknown) => (value == null ? null : String(value));

async function getJson(fetchImpl: FetchLike, path: string, init?: RequestInit): Promise<unknown> {
  const response = await fetchImpl(`${ENROLL_ORIGIN}${path}`, {
    ...init,
    headers: { Accept: "application/json", ...(init?.headers ?? {}) },
    credentials: "omit",
    signal: AbortSignal.timeout(20000),
  });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function searchHits(
  fetchImpl: FetchLike,
  request: CourseSearchRequest,
  filters: unknown[],
): Promise<Json[]> {
  const body = (await getJson(fetchImpl, "/api/search/v2", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      selectedTerm: request.termCode,
      queryString: request.query,
      filters,
      page: 1,
      pageSize: 50,
      sortOrder: "SCORE",
    }),
  })) as { hits?: unknown };
  return Array.isArray(body?.hits) ? (body.hits as Json[]) : [];
}

function pickHit(hits: Json[], request: CourseSearchRequest): Json | undefined {
  const inTerm = hits.filter((h) => String(h.termCode) === request.termCode);
  if (request.designation) {
    // UW's ranking is fuzzy ("E C E 230" does not come back first), so never take the top hit
    // for a named course: it must be that exact course.
    const wanted = norm(request.designation);
    return inTerm.find((h) => norm(h.courseDesignation) === wanted);
  }
  return inTerm[0];
}

export function trimPackage(raw: Json): LivePackage {
  const status = (raw.packageEnrollmentStatus ?? {}) as Json;
  const unique = (raw.enrollmentPackageUniqueId ?? {}) as Json;
  const sections = Array.isArray(raw.sections) ? (raw.sections as Json[]) : [];
  return {
    termCode: String(raw.termCode),
    subjectCode: String(raw.subjectCode),
    courseId: String(raw.courseId),
    enrollmentClassNumber: Number(raw.enrollmentClassNumber),
    packageEnrollmentStatus: {
      status: str(status.status),
      availableSeats: num(status.availableSeats),
      waitlistTotal: num(status.waitlistTotal),
    },
    enrollmentPackageUniqueId: { packageId: str(unique.packageId) },
    sections: sections.slice(0, 10).map((section) => ({
      type: String(section.type ?? "?"),
      sectionNumber: String(section.sectionNumber ?? "?"),
      classMeetings: (Array.isArray(section.classMeetings) ? (section.classMeetings as Json[]) : [])
        .slice(0, 20)
        .map((meeting) => ({
          meetingType: str(meeting.meetingType),
          meetingTimeStart: num(meeting.meetingTimeStart),
          meetingTimeEnd: num(meeting.meetingTimeEnd),
          meetingDaysList: Array.isArray(meeting.meetingDaysList)
            ? (meeting.meetingDaysList as unknown[]).map(String).slice(0, 7)
            : [],
        })),
    })),
  };
}

export async function searchCourse(
  request: CourseSearchRequest,
  fetchImpl: FetchLike = fetch,
): Promise<CourseSearchResult> {
  try {
    let hit: Json | undefined;
    try {
      hit = pickHit(await searchHits(fetchImpl, request, PUBLISHED_PACKAGES_FILTER), request);
    } catch {
      hit = undefined; // the guessed filter may be rejected; the plain search is known to work
    }
    hit ??= pickHit(await searchHits(fetchImpl, request, []), request);
    if (!hit) return { outcome: "not_found" };

    const subject = (hit.subject ?? {}) as Json;
    const course: LiveCourse = {
      // pickHit only returns hits whose termCode equals the requested one.
      term_code: request.termCode,
      subject_code: String(subject.subjectCode),
      course_id: String(hit.courseId),
      designation: norm(hit.courseDesignation),
      title: String(hit.title ?? "").slice(0, 200),
    };
    const raw = await getJson(
      fetchImpl,
      `/api/search/v2/enrollmentPackages/${encodeURIComponent(request.termCode)}/` +
        `${encodeURIComponent(course.subject_code)}/${encodeURIComponent(course.course_id)}`,
    );
    if (!Array.isArray(raw)) return { outcome: "error", detail: "unexpected packages response" };
    // Keep only packages in the requested term, so another semester's seats can never be shown
    // as this one's. The backend re-checks the term and also drops other courses' packages.
    const packages = (raw as Json[])
      .filter((p) => String(p.termCode) === request.termCode)
      .slice(0, MAX_PACKAGES)
      .map(trimPackage);
    if (raw.length > 0 && packages.length === 0) {
      return { outcome: "error", detail: `UW returned no packages for term ${request.termCode}` };
    }
    return { outcome: "found", course, packages };
  } catch (error) {
    return { outcome: "error", detail: error instanceof Error ? error.message : "request failed" };
  }
}
