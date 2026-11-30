// The side panel's API client now lives in lib/api.ts so the background worker can share it
// (bearer token and backend URL come from Settings). Re-exported here for existing imports.
export * from "../../lib/api";
