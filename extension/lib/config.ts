// Backend connection settings. Build-time default from WXT_BACKEND_URL (falls back to the local
// backend); the user can override URL and bearer token in Settings. Stored in
// browser.storage.local only. The token is never logged or shown back after saving.

export const DEFAULT_BACKEND_URL: string =
  (import.meta.env.WXT_BACKEND_URL as string | undefined)?.replace(/\/+$/, "") ||
  "http://127.0.0.1:8000";

const STORAGE_KEY = "jev-backend";

export interface BackendConfig {
  baseUrl: string;
  token: string | null;
}

export function normalizeBaseUrl(value: string): string {
  const url = new URL(value.trim());
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new Error("Backend URL must start with http:// or https://");
  }
  const local = ["127.0.0.1", "localhost"].includes(url.hostname);
  if (url.protocol === "http:" && !local) {
    throw new Error("Use https:// for a non-local backend");
  }
  return url.origin;
}

export async function getBackendConfig(): Promise<BackendConfig> {
  try {
    const stored = (await browser.storage.local.get(STORAGE_KEY))[STORAGE_KEY] as
      | Partial<BackendConfig>
      | undefined;
    return {
      baseUrl: stored?.baseUrl || DEFAULT_BACKEND_URL,
      token: stored?.token || null,
    };
  } catch {
    return { baseUrl: DEFAULT_BACKEND_URL, token: null };
  }
}

export async function saveBackendConfig(update: {
  baseUrl?: string;
  token?: string | null;
}): Promise<BackendConfig> {
  const current = await getBackendConfig();
  const next: BackendConfig = {
    baseUrl: update.baseUrl !== undefined ? normalizeBaseUrl(update.baseUrl) : current.baseUrl,
    token: update.token !== undefined ? update.token?.trim() || null : current.token,
  };
  await browser.storage.local.set({ [STORAGE_KEY]: next });
  return next;
}

/** Host permission for a non-default backend, requested at runtime (optional permission). */
export async function ensureHostPermission(baseUrl: string): Promise<boolean> {
  const origins = [`${new URL(baseUrl).origin}/*`];
  try {
    if (await browser.permissions.contains({ origins })) return true;
    return await browser.permissions.request({ origins });
  } catch {
    return false;
  }
}
