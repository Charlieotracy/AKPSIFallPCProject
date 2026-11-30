import { describe, expect, it, vi } from "vitest";
import { loadInTab, type TabLike, type TabsApi } from "../lib/tabs";

const URL_A = "http://127.0.0.1:8000/fixtures/prairietest/exam-slots.html";
type Listener = Parameters<TabsApi["onUpdated"]["addListener"]>[0];

function fakeTabs(overrides: Partial<TabsApi> = {}) {
  const listeners = new Set<Listener>();
  const state = new Map<number, TabLike>();
  const api: TabsApi & { listeners: Set<Listener>; fire: (id: number, tab: TabLike) => void } = {
    listeners,
    fire(id, tab) {
      state.set(id, tab);
      for (const l of [...listeners]) l(id, { status: tab.status }, tab);
    },
    create: vi.fn(async () => ({ id: 7, status: "loading", url: URL_A })),
    update: vi.fn(async (id: number) => state.get(id)),
    get: vi.fn(async (id: number) => state.get(id) ?? { id, status: "loading", url: URL_A }),
    onUpdated: {
      addListener: (l) => listeners.add(l),
      removeListener: (l) => listeners.delete(l),
    },
    ...overrides,
  };
  return api;
}

describe("loadInTab", () => {
  it("resolves when the page completes before tabs.create returns (the reported race)", async () => {
    const tabs = fakeTabs();
    tabs.create = vi.fn(async () => {
      tabs.fire(7, { id: 7, status: "complete", url: URL_A }); // 1 ms page load
      return { id: 7, status: "loading", url: URL_A };
    });
    tabs.get = vi.fn(async () => ({ id: 7, status: "loading", url: URL_A })); // stale read
    await expect(loadInTab(tabs, URL_A, { timeoutMs: 200 })).resolves.toBe(7);
    expect(tabs.listeners.size).toBe(0);
  });

  it("resolves from the recheck when no event arrives after listening", async () => {
    const tabs = fakeTabs({ get: vi.fn(async () => ({ id: 7, status: "complete", url: URL_A })) });
    await expect(loadInTab(tabs, URL_A, { timeoutMs: 200 })).resolves.toBe(7);
    expect(tabs.listeners.size).toBe(0);
  });

  it("waits for a later complete event", async () => {
    const tabs = fakeTabs();
    setTimeout(() => tabs.fire(7, { id: 7, status: "complete", url: URL_A }), 20);
    await expect(loadInTab(tabs, URL_A, { timeoutMs: 500 })).resolves.toBe(7);
  });

  it("does not mistake the previous page's complete status for the new URL", async () => {
    const tabs = fakeTabs({
      get: vi.fn(async () => ({ id: 3, status: "complete", url: "http://127.0.0.1:8000/other" })),
    });
    const loading = loadInTab(tabs, URL_A, { existingTabId: 3, timeoutMs: 100 });
    await expect(loading).rejects.toThrow("took too long");
    expect(tabs.update).toHaveBeenCalledWith(3, { url: URL_A, active: true });
  });

  it("times out and always removes its listener", async () => {
    const tabs = fakeTabs();
    await expect(loadInTab(tabs, URL_A, { timeoutMs: 30 })).rejects.toThrow("took too long");
    expect(tabs.listeners.size).toBe(0);
  });

  it("cleans up when creating the tab fails", async () => {
    const tabs = fakeTabs({ create: vi.fn(async () => Promise.reject(new Error("no window"))) });
    await expect(loadInTab(tabs, URL_A, { timeoutMs: 30 })).rejects.toThrow("no window");
    expect(tabs.listeners.size).toBe(0);
  });

  it("reuses a loaded tab without navigating when asked", async () => {
    const tabs = fakeTabs({ get: vi.fn(async () => ({ id: 3, status: "complete", url: URL_A })) });
    await expect(
      loadInTab(tabs, URL_A, { existingTabId: 3, navigate: false, timeoutMs: 100 }),
    ).resolves.toBe(3);
    expect(tabs.update).toHaveBeenCalledWith(3, { active: true });
  });
});
