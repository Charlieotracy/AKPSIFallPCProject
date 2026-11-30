import { beforeEach, describe, expect, it, vi } from "vitest";
import { fakeBrowser } from "wxt/testing/fake-browser";
import { ApiError, getStatus, runTask } from "../lib/api";
import { DEFAULT_BACKEND_URL, normalizeBaseUrl, saveBackendConfig } from "../lib/config";
import { fixtureUrl, isFixtureUrl } from "../lib/messages";
import type { Task } from "../shared/types";

const task = { id: "t1", version: 3 } as Task;

describe("API client", () => {
  beforeEach(() => {
    fakeBrowser.reset();
    vi.restoreAllMocks();
  });

  it("calls the default local backend without a token", async () => {
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(JSON.stringify({ user: "dev-user" }), { status: 200 }));
    await getStatus();
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe(`${DEFAULT_BACKEND_URL}/status`);
    expect((init!.headers as Record<string, string>).Authorization).toBeUndefined();
  });

  it("sends the saved bearer token to the configured backend", async () => {
    await saveBackendConfig({ baseUrl: "https://jev.example.edu/", token: " jevuw_abc " });
    const fetchMock = vi
      .spyOn(globalThis, "fetch")
      .mockResolvedValue(new Response(JSON.stringify({}), { status: 200 }));
    await runTask(task);
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe("https://jev.example.edu/tasks/t1/run");
    expect((init!.headers as Record<string, string>).Authorization).toBe("Bearer jevuw_abc");
    expect(JSON.parse(init!.body as string)).toEqual({ expected_version: 3 });
  });

  it("maps errors to friendly messages", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(new Response("{}", { status: 403 }));
    await expect(runTask(task)).rejects.toMatchObject({ status: 403 });
    vi.spyOn(globalThis, "fetch").mockRejectedValue(new TypeError("network"));
    await expect(getStatus()).rejects.toBeInstanceOf(ApiError);
  });

  it("requires https for non-local backends", () => {
    expect(normalizeBaseUrl("http://127.0.0.1:8000/")).toBe("http://127.0.0.1:8000");
    expect(() => normalizeBaseUrl("http://jev.example.edu")).toThrow(/https/);
    expect(() => normalizeBaseUrl("ftp://x")).toThrow();
  });

  it("only allows the CBTF adapter on the local fixture page", () => {
    expect(fixtureUrl("http://127.0.0.1:8000", "/fixtures/prairietest/exam-slots.html")).toBe(
      "http://127.0.0.1:8000/fixtures/prairietest/exam-slots.html",
    );
    expect(() => fixtureUrl("https://jev.example.edu", "/fixtures/prairietest/x.html")).toThrow();
    expect(() => fixtureUrl("http://127.0.0.1:8000", "https://us.prairietest.com/")).toThrow();
    expect(isFixtureUrl("https://us.prairietest.com/fixtures/prairietest/a")).toBe(false);
  });
});
