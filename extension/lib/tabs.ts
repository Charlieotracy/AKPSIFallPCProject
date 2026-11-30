// Open or reuse a tab and wait until it has loaded a given URL, without load-event races.
//
// The onUpdated listener is registered BEFORE navigating, completions seen before the tab id is
// known are remembered, and the tab is re-checked after navigating, so a page that loads in
// 1 ms can't slip between "check" and "listen". Only a "complete" for the target URL counts
// (right after tabs.update the tab can still report the previous page as complete). The
// listener and timer are removed on every outcome.

export interface TabLike {
  id?: number;
  status?: string;
  url?: string;
}

type UpdatedListener = (tabId: number, info: { status?: string; url?: string }, tab: TabLike) => void;

export interface TabsApi {
  create(props: { url: string; active: boolean }): Promise<TabLike>;
  update(tabId: number, props: { url?: string; active?: boolean }): Promise<TabLike | undefined>;
  get(tabId: number): Promise<TabLike>;
  onUpdated: {
    addListener(listener: UpdatedListener): void;
    removeListener(listener: UpdatedListener): void;
  };
}

function sameUrl(a: string | undefined, b: string): boolean {
  if (!a) return false;
  try {
    return new URL(a).href === new URL(b).href;
  } catch {
    return false;
  }
}

/**
 * Navigate `existingTabId` (or a new tab when undefined) to `url` and resolve with the tab id
 * once that URL has finished loading. With `navigate: false` the existing tab is only focused
 * and must already show `url` (it is still awaited if it is loading).
 */
export async function loadInTab(
  tabs: TabsApi,
  url: string,
  { existingTabId, navigate = true, timeoutMs = 15000 }: {
    existingTabId?: number;
    navigate?: boolean;
    timeoutMs?: number;
  } = {},
): Promise<number> {
  const target = new URL(url).href;
  const completed = new Set<number>();
  let tabId: number | undefined = existingTabId;
  let resolveDone!: () => void;
  const done = new Promise<void>((resolve) => (resolveDone = resolve));

  const listener: UpdatedListener = (id, info, tab) => {
    if (info.status !== "complete" || !sameUrl(tab?.url ?? info.url, target)) return;
    completed.add(id);
    if (tabId !== undefined && id === tabId) resolveDone();
  };
  let timer: ReturnType<typeof setTimeout> | undefined;
  const timeout = new Promise<never>((_, reject) => {
    timer = setTimeout(() => reject(new Error("The page took too long to load.")), timeoutMs);
  });

  tabs.onUpdated.addListener(listener);
  try {
    if (tabId === undefined) {
      tabId = (await tabs.create({ url: target, active: true })).id;
      if (tabId === undefined) throw new Error("Couldn't open a tab.");
    } else {
      await tabs.update(tabId, navigate ? { url: target, active: true } : { active: true });
    }
    if (completed.has(tabId)) resolveDone(); // finished before we knew the id
    const current = await tabs.get(tabId);
    if (current.status === "complete" && sameUrl(current.url, target)) resolveDone();
    await Promise.race([done, timeout]);
    return tabId;
  } finally {
    clearTimeout(timer);
    tabs.onUpdated.removeListener(listener);
  }
}
