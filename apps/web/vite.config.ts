import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";

const api = process.env.RVCC_API_URL ?? "http://localhost:8000";

export default defineConfig({
  plugins: [
    react(),
    VitePWA({
      registerType: "autoUpdate",
      manifest: {
        name: "RV Command Center",
        short_name: "RV Center",
        description: "Local RV monitoring and checklists",
        theme_color: "#0d1420",
        background_color: "#0d1420",
        display: "standalone",
        icons: [{ src: "/icon.svg", sizes: "any", type: "image/svg+xml" }],
      },
      workbox: {
        // Cache the app shell only. API data is never served from the service worker,
        // so the UI cannot pretend a write succeeded while the server is unreachable.
        navigateFallbackDenylist: [/^\/api\//],
      },
    }),
  ],
  server: {
    host: true,
    proxy: { "/api": { target: api, ws: true } },
  },
  test: { environment: "jsdom" },
});
