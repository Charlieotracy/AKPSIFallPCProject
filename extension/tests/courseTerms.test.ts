import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { searchCourse } from "../lib/adapters/enrollLive";
import { COURSE_TERMS, defaultCourseTerm, isCourseTerm } from "../lib/terms";

const ENROLL = resolve(__dirname, "../../services/watch-service/src/test/resources/enroll");
const relabel = (name: string, term: string) =>
  (JSON.parse(readFileSync(resolve(ENROLL, name), "utf-8")) as unknown) as Record<string, unknown>;

function searchBody(term: string) {
  const body = relabel("search-v2.json", term) as { hits: Record<string, unknown>[] };
  return { ...body, hits: body.hits.map((h) => ({ ...h, termCode: term })) };
}
function packagesBody(terms: string[]) {
  const raw = relabel("packages-open.json", "") as unknown as Record<string, unknown>[];
  return raw.map((p, i) => ({ ...p, termCode: terms[i % terms.length] }));
}

function uw(searchTerm: string, packageTerms: string[]) {
  const calls: { url: string; selectedTerm?: string }[] = [];
  const fetchImpl = async (url: string, init?: RequestInit) => {
    const body = init?.body ? JSON.parse(init.body as string) : undefined;
    calls.push({ url, selectedTerm: body?.selectedTerm });
    const payload = url.includes("enrollmentPackages")
      ? packagesBody(packageTerms)
      : searchBody(searchTerm);
    return new Response(JSON.stringify(payload), { status: 200 });
  };
  return { calls, fetchImpl };
}

const ECE230 = { query: "E C E 230", designation: "E C E 230" };

describe("course search semester", () => {
  it.each(["1272", "1274"])("searches and looks up packages in term %s", async (term) => {
    const { calls, fetchImpl } = uw(term, [term]);
    const result = await searchCourse({ ...ECE230, termCode: term }, fetchImpl);
    if (result.outcome !== "found") throw new Error(JSON.stringify(result));
    expect(calls.filter((c) => c.selectedTerm).every((c) => c.selectedTerm === term)).toBe(true);
    const packagesCall = calls.find((c) => c.url.includes("enrollmentPackages"))!;
    expect(packagesCall.url).toContain(`/enrollmentPackages/${term}/320/006287`);
    expect(result.course.term_code).toBe(term);
    expect(result.packages.length).toBeGreaterThan(0);
    expect(result.packages.every((p) => p.termCode === term)).toBe(true);
  });

  it("never returns hits from the other semester", async () => {
    const { fetchImpl } = uw("1272", ["1272"]);
    expect((await searchCourse({ ...ECE230, termCode: "1274" }, fetchImpl)).outcome).toBe(
      "not_found",
    );
  });

  it("drops packages from another term", async () => {
    const { fetchImpl } = uw("1274", ["1274", "1272"]);
    const result = await searchCourse({ ...ECE230, termCode: "1274" }, fetchImpl);
    if (result.outcome !== "found") throw new Error(JSON.stringify(result));
    expect(result.packages).toHaveLength(1);
    expect(result.packages[0]!.termCode).toBe("1274");
  });

  it("reports an error instead of mislabeling when every package is another term", async () => {
    const { fetchImpl } = uw("1274", ["1272"]);
    const result = await searchCourse({ ...ECE230, termCode: "1274" }, fetchImpl);
    expect(result).toEqual({ outcome: "error", detail: "UW returned no packages for term 1274" });
  });

  it("starts the selector from the saved choice, else the backend's data", () => {
    expect(COURSE_TERMS.map((t) => t.code)).toEqual(["1272", "1274"]);
    expect(defaultCourseTerm("1274", "browser")).toBe("1274");
    expect(defaultCourseTerm(null, "browser")).toBe("1272");
    expect(defaultCourseTerm(null, "fixture")).toBe("1274");
    expect(defaultCourseTerm("1276", "browser")).toBe("1272");
    expect(isCourseTerm("1276")).toBe(false);
  });
});
