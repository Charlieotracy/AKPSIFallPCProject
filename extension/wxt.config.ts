import { defineConfig } from "wxt";
import tailwindcss from "@tailwindcss/vite";

export default defineConfig({
  modules: ["@wxt-dev/module-react"],
  manifest: {
    name: "Jev UW",
    description: "Your UW-Madison scheduling assistant",
    permissions: ["sidePanel"],
    action: {
      default_title: "Open Jev UW",
    },
  },
  vite: () => ({
    plugins: [tailwindcss()],
  }),
});
