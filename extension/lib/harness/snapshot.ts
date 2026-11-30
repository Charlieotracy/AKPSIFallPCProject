// Page snapshot: indexed interactive elements plus trimmed, redacted text. This is what a
// content script may send to the backend (e.g. for the Jev `success` / `page_state` checks).

import { redact, trimText } from "./redact";

export interface SnapshotElement {
  index: number;
  tag: string;
  type: string | null;
  role: string | null;
  text: string;
  disabled: boolean;
}

export interface PageSnapshot {
  url: string;
  title: string;
  text: string;
  elements: SnapshotElement[];
}

const INTERACTIVE = "a[href], button, input, select, textarea, [role=button], [role=link]";

function visible(el: Element): boolean {
  return !el.closest("[hidden]") && (el as HTMLElement).style?.display !== "none";
}

export function interactiveElements(doc: Document): Element[] {
  return Array.from(doc.querySelectorAll(INTERACTIVE)).filter(visible);
}

export function buildSnapshot(doc: Document, maxText = 4000): PageSnapshot {
  const elements = interactiveElements(doc).map((el, index) => {
    const input = el as HTMLInputElement;
    const isPassword = el.tagName === "INPUT" && input.type === "password";
    const label =
      el.getAttribute("aria-label") ||
      (el.tagName === "INPUT" ? input.placeholder || input.name : el.textContent) ||
      "";
    return {
      index,
      tag: el.tagName.toLowerCase(),
      type: el.getAttribute("type"),
      role: el.getAttribute("role"),
      // Never read a field's value; password fields are only ever named.
      text: isPassword ? "[password field]" : redact(trimText(label, 80)),
      disabled: (el as HTMLButtonElement).disabled === true,
    };
  });
  const body = doc.body ? visibleText(doc.body) : "";
  return {
    url: doc.location?.href ?? "",
    title: redact(doc.title),
    text: redact(trimText(body, maxText)),
    elements,
  };
}

function visibleText(root: HTMLElement): string {
  const parts: string[] = [];
  const walker = root.ownerDocument.createTreeWalker(root, 4 /* NodeFilter.SHOW_TEXT */);
  for (let node = walker.nextNode(); node; node = walker.nextNode()) {
    const parent = node.parentElement;
    if (!parent || parent.closest("script, style, [hidden]")) continue;
    parts.push(node.textContent ?? "");
  }
  return parts.join(" ");
}
