import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { searchCourse, trimPackage } from "../lib/adapters/enrollLive";

const fixture = (name: string) =>
  readFileSync(
    resolve(__dirname, "../../services/watch-service/src/test/resources/enroll", name),
    "utf-8",
  );
const json = (body: string, status = 200) => new Response(body, { status });

const ECE230 = { query: "E C E 230", designation: "E C E 230", termCode: "1272" };

function uw(options: { rejectFilter?: boolean } = {}) {
  const calls: { url: string; body?: { filters: unknown[]; queryString: string } }[] = [];
  const fetchImpl = async (url: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    calls.push({ url, body });
    expect(init?.credentials).toBe("omit");
    if (url.includes("enrollmentPackages")) return json(fixture("packages-open.json"));
    if (options.rejectFilter && body.filters.length > 0) return json("{}", 400);
    return json(fixture("search-v2.json"));
  };
  return { calls, fetchImpl };
}

describe("live course search", () => {
  it("picks the exact course, not the top hit, then fetches its packages", async () => {
    const { calls, fetchImpl } = uw();
    const result = await searchCourse(ECE230, fetchImpl);
    if (result.outcome !== "found") throw new Error(JSON.stringify(result));

    // The captured search returns E C E 235 first; 230 is second.
    expect(result.course).toEqual({
      term_code: "1272",
      subject_code: "320",
      course_id: "006287",
      designation: "E C E 230",
      title: "Circuit Analysis",
    });
    expect(calls.map((c) => c.url)).toEqual([
      "https://public.enroll.wisc.edu/api/search/v2",
      "https://public.enroll.wisc.edu/api/search/v2/enrollmentPackages/1272/320/006287",
    ]);
    expect(calls[0]!.body).toMatchObject({
      selectedTerm: "1272",
      queryString: "E C E 230",
      page: 1,
      pageSize: 50,
      sortOrder: "SCORE",
    });
    expect(result.packages.map((p) => p.enrollmentClassNumber).sort()).toEqual([29465, 35921]);
  });

  it("retries without the guessed filter when UW rejects it", async () => {
    const { calls, fetchImpl } = uw({ rejectFilter: true });
    const result = await searchCourse(ECE230, fetchImpl);
    expect(result.outcome).toBe("found");
    expect(calls[0]!.body!.filters).toHaveLength(1);
    expect(calls[1]!.body!.filters).toEqual([]);
  });

  it("reports not_found when the named course isn't among the hits", async () => {
    const { fetchImpl } = uw();
    const result = await searchCourse({ ...ECE230, query: "E C E 999", designation: "E C E 999" }, fetchImpl);
    expect(result).toEqual({ outcome: "not_found" });
  });

  it("ignores hits from another term", async () => {
    const { fetchImpl } = uw();
    expect(await searchCourse({ ...ECE230, termCode: "1274" }, fetchImpl)).toEqual({
      outcome: "not_found",
    });
  });

  it("takes the top hit for a keyword search", async () => {
    const { fetchImpl } = uw();
    const result = await searchCourse({ query: "circuits", designation: null, termCode: "1272" }, fetchImpl);
    expect(result.outcome === "found" && result.course.designation).toBe("E C E 235");
  });

  it("reports an error when UW is unreachable", async () => {
    const result = await searchCourse(ECE230, async () => {
      throw new TypeError("Failed to fetch");
    });
    expect(result).toEqual({ outcome: "error", detail: "Failed to fetch" });
    expect(await searchCourse(ECE230, async () => json("Forbidden", 403))).toEqual({
      outcome: "error",
      detail: "HTTP 403",
    });
  });

  it("keeps only seats, section names and meeting times", () => {
    const raw = JSON.parse(fixture("packages-open.json"))[0];
    const trimmed = trimPackage(raw);
    expect(Object.keys(trimmed).sort()).toEqual([
      "courseId",
      "enrollmentClassNumber",
      "enrollmentPackageUniqueId",
      "packageEnrollmentStatus",
      "sections",
      "subjectCode",
      "termCode",
    ]);
    expect(Object.keys(trimmed.sections[0]!).sort()).toEqual(["classMeetings", "sectionNumber", "type"]);
    expect(JSON.stringify(trimmed)).not.toMatch(/instructor|building|room/i);
    expect(trimmed.packageEnrollmentStatus.availableSeats).toBeGreaterThan(0);
  });
});
