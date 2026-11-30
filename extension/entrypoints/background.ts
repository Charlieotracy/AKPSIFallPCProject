// Service worker: opens the side panel, runs the CBTF fixture adapter in a tab on the panel's
// behalf, authorizes commits with the backend, and turns seat-open alerts into notifications.
import { ackAlert, commitCandidate, listAlerts } from "../lib/api";
import { getBackendConfig } from "../lib/config";
import { loadInTab, type TabsApi } from "../lib/tabs";
import {
  fixtureUrl,
  isFixtureUrl,
  isOwnExtensionPage,
  type AdapterResponse,
  type AuthorizeRequest,
  type ContentRequest,
  type PanelRequest,
} from "../lib/messages";

const ALERT_ALARM = "jev-alerts";

async function openFixtureTab(url: string, reload: boolean): Promise<number> {
  const pattern = `${new URL(url).origin}/fixtures/prairietest/*`;
  const [existing] = await browser.tabs.query({ url: pattern });
  const reuse = existing?.id !== undefined;
  return loadInTab(browser.tabs as unknown as TabsApi, url, {
    existingTabId: existing?.id,
    // Search reloads (fresh list); book keeps the page the user just saw, if it's the same URL.
    navigate: !reuse || reload || existing?.url !== url,
  });
}

async function sendToTab<T>(tabId: number, message: ContentRequest): Promise<T> {
  let lastError: unknown;
  for (let attempt = 0; attempt < 10; attempt++) {
    try {
      return (await browser.tabs.sendMessage(tabId, message)) as T;
    } catch (error) {
      lastError = error; // content script not injected yet
      await new Promise((resolve) => setTimeout(resolve, 200));
    }
  }
  throw lastError instanceof Error ? lastError : new Error("The page didn't respond.");
}

async function handlePanel(message: PanelRequest): Promise<unknown> {
  const { baseUrl } = await getBackendConfig();
  const url = fixtureUrl(baseUrl, message.path);
  if (message.type === "adapter:search") {
    const tabId = await openFixtureTab(url, true);
    return sendToTab(tabId, { type: "cbtf:search" });
  }
  // Book on the page the search ran on (no reload), so the user sees the same list.
  const tabId = await openFixtureTab(url, false);
  return sendToTab(tabId, {
    type: "cbtf:book",
    taskId: message.taskId,
    candidateId: message.candidateId,
    slotId: message.slotId,
    confirmToken: message.confirmToken,
  });
}

async function authorize(message: AuthorizeRequest): Promise<{ ok: boolean; error?: string }> {
  try {
    await commitCandidate(message.taskId, message.candidateId, message.confirmToken);
    return { ok: true };
  } catch (error) {
    return { ok: false, error: error instanceof Error ? error.message : "refused" };
  }
}

async function deliverAlerts(): Promise<void> {
  let alerts;
  try {
    alerts = await listAlerts(true);
  } catch {
    return; // backend offline; try again next alarm
  }
  for (const alert of alerts) {
    await browser.notifications.create(`jev-alert:${alert.id}`, {
      type: "basic",
      iconUrl: browser.runtime.getURL("/icon/128.png"),
      title: alert.title,
      message: alert.message,
    });
    if (alert.url) {
      await browser.storage.session.set({ [`jev-alert:${alert.id}`]: alert.url });
    }
    await ackAlert(alert.id).catch(() => undefined);
  }
}

export default defineBackground(() => {
  browser.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => undefined);

  browser.alarms.create(ALERT_ALARM, { periodInMinutes: 1 });
  browser.alarms.onAlarm.addListener((alarm) => {
    if (alarm.name === ALERT_ALARM) void deliverAlerts();
  });

  browser.notifications.onClicked.addListener(async (id) => {
    const stored = await browser.storage.session.get(id);
    const url = stored[id] as string | undefined;
    if (url?.startsWith("https://")) await browser.tabs.create({ url });
    await browser.notifications.clear(id);
  });

  browser.runtime.onMessage.addListener((message, sender, sendResponse) => {
    if (sender.id !== browser.runtime.id) return;
    const type = (message as { type?: string })?.type;

    if (type === "cbtf:authorize") {
      // Only the fixture content script may ask, and only the backend can say yes.
      if (!isFixtureUrl(sender.tab?.url)) {
        sendResponse({ ok: false, error: "not a fixture page" });
        return;
      }
      authorize(message as AuthorizeRequest).then(sendResponse);
      return true;
    }

    const fromPanel = isOwnExtensionPage(sender, browser.runtime.id, browser.runtime.getURL("/"));

    if (type === "adapter:search" || type === "adapter:book") {
      // This extension's own pages only (side panel or sidepanel.html in a tab), never a web page.
      if (!fromPanel) {
        sendResponse({ ok: false, error: "Only the Jev side panel can run adapters." });
        return;
      }
      handlePanel(message as PanelRequest).then(
        (result) => sendResponse({ ok: true, result } satisfies AdapterResponse<unknown>),
        (error: unknown) =>
          sendResponse({
            ok: false,
            error: error instanceof Error ? error.message : "Adapter failed.",
          } satisfies AdapterResponse<unknown>),
      );
      return true;
    }

    if (type === "alerts:poll") {
      if (!fromPanel) return;
      deliverAlerts().then(() => sendResponse({ ok: true }));
      return true;
    }
  });
});
