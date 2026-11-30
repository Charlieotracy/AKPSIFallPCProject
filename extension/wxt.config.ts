import { defineConfig } from "wxt";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  modules: ["@wxt-dev/module-react"],
  manifest: {
    name: "Jev UW",
    description: "Your UW-Madison scheduling assistant",
    permissions: ["sidePanel"],
    host_permissions: ["http://127.0.0.1:8000/*"],
    action: {
      default_title: "Open Jev UW",
    },
  },
  vite: () => ({
    plugins: [tailwindcss()],
  }),
});

