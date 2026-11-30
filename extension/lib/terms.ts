// Semesters the course search supports. Must match backend/app/courses/terms.py.

export type CourseTerm = "1272" | "1274";

export const COURSE_TERMS: { code: CourseTerm; name: string }[] = [
  { code: "1272", name: "Fall 2026" },
  { code: "1274", name: "Spring 2027" },
];

export const termName = (code: CourseTerm) =>
  COURSE_TERMS.find((t) => t.code === code)?.name ?? code;

export function isCourseTerm(value: unknown): value is CourseTerm {
  return value === "1272" || value === "1274";
}

/**
 * The selector's starting value: the saved choice, else the term the backend's data covers
 * (the fixture catalog is Spring 2027; live UW search defaults to the current Fall 2026).
 */
export function defaultCourseTerm(saved: unknown, courseSource: string | undefined): CourseTerm {
  if (isCourseTerm(saved)) return saved;
  return courseSource === "fixture" ? "1274" : "1272";
}
