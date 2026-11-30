import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";
import { ENROLL_ORIGIN, probeEnrollApi, probeVerdict } from "../lib/adapters/enrollProbe";

const fixture = (name: string) =>
  readFileSync(
    resolve(__dirname, "../../services/watch-service/src/test/resources/enroll", name),
    "utf-8",
  );

const json = (body: string, status = 200) => new Response(body, { status });

describe("enroll API probe", () => {
  it("reports reachable when the captured packages response comes back", async () => {
    const calls: string[] = [];
    const results = await probeEnrollApi(async (url, init) => {
      calls.push(`${init?.method ?? "GET"} ${url}`);
      if (url.includes("enrollmentPackages")) return json(fixture("packages-open.json"));
      if (url.endsWith("/aggregate")) return json("{}", 404);
      return json(fixture("search-v2.json"));
    });

    expect(calls).toEqual([
      `GET ${ENROLL_ORIGIN}/api/search/v2/enrollmentPackages/1272/320/006287`,
      `GET ${ENROLL_ORIGIN}/api/search/v2/aggregate`,
      `POST ${ENROLL_ORIGIN}/api/search/v2`,
    ]);
    expect(results[0]).toMatchObject({ name: "packages", ok: true, summary: "2 packages, 2 with open seats" });
    expect(results[1]).toMatchObject({ name: "terms", ok: false, status: 404 });
    expect(results[2]!.summary).toBe("5 hits; first: E C E 235 (term 1272)");
    expect(probeVerdict(results)).toMatch(/^Reachable: /);
  });

  it("never sends cookies", async () => {
    const seen: RequestInit[] = [];
    await probeEnrollApi(async (_url, init) => {
      seen.push(init!);
      return json("[]");
    });
    expect(seen.every((init) => init.credentials === "omit")).toBe(true);
  });

  it("reports blocked when everything is 403", async () => {
    const results = await probeEnrollApi(async () => json("Forbidden", 403));
    expect(probeVerdict(results)).toMatch(/^Blocked/);
  });

  it("reports no response on network errors", async () => {
    const results = await probeEnrollApi(async () => {
      throw new TypeError("Failed to fetch");
    });
    expect(results.every((r) => r.status === null)).toBe(true);
    expect(probeVerdict(results)).toMatch(/^No response/);
  });

  it("separates 'not blocked' from 'sample not found'", async () => {
    const results = await probeEnrollApi(async () => json("{}", 404));
    expect(probeVerdict(results)).toMatch(/not blocked/);
  });
});
