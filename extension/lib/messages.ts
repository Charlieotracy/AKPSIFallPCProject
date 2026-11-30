// Runtime message contract: side panel <-> background <-> CBTF fixture content script.

import type { AdapterCandidate, BookResult, PageState } from "./adapters/prairietestFixture";

// The CBTF adapter runs only on the saved fixture page served by a local backend on port 8000.
export const FIXTURE_ORIGINS = ["http://127.0.0.1:8000", "http://localhost:8000"];
export const FIXTURE_PATH_PREFIX = "/fixtures/prairietest/";

export type PanelRequest =
  | { type: "adapter:search"; path: string }
  | {
      type: "adapter:book";
      path: string;
      taskId: string;
      candidateId: string;
      slotId: string;
      confirmToken: string;
    };

export type ContentRequest =
  | { type: "cbtf:search" }
  | { type: "cbtf:book"; taskId: string; candidateId: string; slotId: string; confirmToken: string };

export interface AuthorizeRequest {
  type: "cbtf:authorize";
  taskId: string;
  candidateId: string;
  confirmToken: string;
}

export interface SearchResponse {
  pageState: PageState;
  candidates: AdapterCandidate[];
}

export type AdapterResponse<T> = { ok: true; result: T } | { ok: false; error: string };
export type BookResponse = BookResult;

export function fixtureUrl(baseUrl: string, path: string): string {
  const url = new URL(path, baseUrl);
  if (!FIXTURE_ORIGINS.includes(url.origin) || !url.pathname.startsWith(FIXTURE_PATH_PREFIX)) {
    throw new Error(
      "The CBTF adapter only runs on the saved fixture page of a local backend " +
        "(http://127.0.0.1:8000). Live exam sites are not supported.",
    );
  }
  return url.toString();
}

export function isFixtureUrl(value: string | undefined): boolean {
  if (!value) return false;
  try {
    const url = new URL(value);
    return FIXTURE_ORIGINS.includes(url.origin) && url.pathname.startsWith(FIXTURE_PATH_PREFIX);
  } catch {
    return false;
  }
}

export interface SenderLike {
  id?: string;
  url?: string;
  tab?: { url?: string } | undefined;
}

/**
 * True for messages from this extension's own pages: the side panel, or sidepanel.html opened
 * as a tab (projector demos, automated QA), which Chrome reports with `sender.tab` set.
 * False for content scripts and anything running on a web page.
 */
export function isOwnExtensionPage(sender: SenderLike, extensionId: string, extensionBaseUrl: string): boolean {
  if (sender.id !== extensionId) return false;
  // Prefix match, not URL.origin: non-special schemes such as chrome-extension: can report a
  // "null" origin. The base is browser.runtime.getURL("/"), e.g. chrome-extension://<id>/.
  const base = extensionBaseUrl.endsWith("/") ? extensionBaseUrl : `${extensionBaseUrl}/`;
  const fromOwnPage = (value: string | undefined) => Boolean(value?.startsWith(base));
  if (sender.tab) return fromOwnPage(sender.tab.url) && fromOwnPage(sender.url);
  return sender.url === undefined || fromOwnPage(sender.url);
}
