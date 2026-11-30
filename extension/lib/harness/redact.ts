// Redaction applied before any page text leaves the browser (team plan, "Security").
// Removes emails, long numeric IDs, date-of-birth-like dates and "signed in as" names.

const PATTERNS: Array<[RegExp, string]> = [
  [/[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}/g, "[email]"],
  [/\b(signed in as|logged in as|welcome,?)\s+[^·|\n(]{1,60}/gi, "$1 [name]"],
  [/\bID\s*:?\s*\d{6,}\b/gi, "ID [id]"],
  [/\b\d{9,10}\b/g, "[id]"],
  [/\b\d{1,2}\/\d{1,2}\/(19|20)\d{2}\b/g, "[date]"],
  [/\b(19|20)\d{2}-\d{2}-\d{2}\b(?!T)/g, "[date]"],
];

export function redact(text: string): string {
  return PATTERNS.reduce((acc, [pattern, replacement]) => acc.replace(pattern, replacement), text);
}

export function trimText(text: string, max = 4000): string {
  const collapsed = text.replace(/\s+/g, " ").trim();
  return collapsed.length > max ? `${collapsed.slice(0, max)}…` : collapsed;
}
