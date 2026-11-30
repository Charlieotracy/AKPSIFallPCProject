import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { JSDOM } from "jsdom";

const FIXTURES = resolve(__dirname, "../../fixtures/prairietest");

/** Load a saved fixture page with its inline script running, like the real tab. */
export function loadFixture(name: string): Document {
  const html = readFileSync(resolve(FIXTURES, name), "utf-8");
  const dom = new JSDOM(html, {
    runScripts: "dangerously",
    url: `http://127.0.0.1:8000/fixtures/prairietest/${name}`,
  });
  return dom.window.document;
}
