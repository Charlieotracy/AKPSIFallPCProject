import { defineConfig } from "wxt";
import tailwindcss from "@tailwindcss/vite";

// WXT_BACKEND_URL (build time) sets the default backend; the user can change it in Settings.
// Its origin is added to host_permissions. Other https backends are optional permissions,
// requested at runtime when the user saves that URL.
const LOCAL_BACKENDS = ["http://127.0.0.1:8000/*", "http://localhost:8000/*"];
const configured = process.env.WXT_BACKEND_URL
  ? `${new URL(process.env.WXT_BACKEND_URL).origin}/*`
  : null;

export default defineConfig({
  modules: ["@wxt-dev/module-react"],
  manifest: {
    name: "Jev UW",
    description: "Your UW-Madison scheduling assistant",
    permissions: ["sidePanel", "storage", "alarms", "notifications"],
    host_permissions: Array.from(new Set([...LOCAL_BACKENDS, ...(configured ? [configured] : [])])),
    optional_host_permissions: ["https://*/*"],
    action: {
      default_title: "Open Jev UW",
    },
  },
  vite: () => ({
    plugins: [tailwindcss()],
  }),
});
