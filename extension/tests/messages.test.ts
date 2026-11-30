import { describe, expect, it } from "vitest";
import { isOwnExtensionPage } from "../lib/messages";

const ID = "abcdefghijklmnopabcdefghijklmnop";
const ORIGIN = `chrome-extension://${ID}`;
const PANEL = `${ORIGIN}/sidepanel.html`;

describe("isOwnExtensionPage", () => {
  it("accepts the side panel (no tab)", () => {
    expect(isOwnExtensionPage({ id: ID, url: PANEL }, ID, ORIGIN)).toBe(true);
  });

  it("accepts sidepanel.html opened as a tab (regression: was rejected silently)", () => {
    expect(isOwnExtensionPage({ id: ID, url: PANEL, tab: { url: PANEL } }, ID, `${ORIGIN}/`)).toBe(
      true,
    );
  });

  it("rejects content scripts on web pages", () => {
    const web = "http://127.0.0.1:8000/fixtures/prairietest/exam-slots.html";
    expect(isOwnExtensionPage({ id: ID, url: web, tab: { url: web } }, ID, ORIGIN)).toBe(false);
    const live = "https://us.prairietest.com/";
    expect(isOwnExtensionPage({ id: ID, url: live, tab: { url: live } }, ID, ORIGIN)).toBe(false);
  });

  it("rejects a tab whose frame URL is ours but tab URL is not, and other extensions", () => {
    expect(
      isOwnExtensionPage({ id: ID, url: PANEL, tab: { url: "https://evil.example/" } }, ID, ORIGIN),
    ).toBe(false);
    expect(isOwnExtensionPage({ id: "other", url: PANEL }, ID, ORIGIN)).toBe(false);
    const otherOrigin = "chrome-extension://zzzzzzzzzzzzzzzzzzzzzzzzzzzzzzzz/x.html";
    expect(isOwnExtensionPage({ id: ID, url: otherOrigin, tab: { url: otherOrigin } }, ID, ORIGIN)).toBe(
      false,
    );
  });
});
