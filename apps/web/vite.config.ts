import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
import { VitePWA } from "vite-plugin-pwa";
import pkg from "./package.json" with { type: "json" };

const api = process.env.RVCC_API_URL ?? "http://localhost:8000";

export default defineConfig({
  // Lets the running app notice when the server has been updated (see core/updates.ts).
  define: { __APP_VERSION__: JSON.stringify(pkg.version) },
  plugins: [
    react(),
    VitePWA({
      registerType: "autoUpdate",
      // Registered from core/updates.ts, which also checks for updates periodically.
      injectRegister: false,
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
        // Map tiles from the (configurable) tile server are kept for offline use on the road.
        // Any cross-origin URL ending in /z/x/y.png counts as a tile.
        runtimeCaching: [{
          urlPattern: ({ url, sameOrigin }) => !sameOrigin && /\/\d+\/\d+\/\d+(@2x)?\.(png|jpe?g|webp)$/.test(url.pathname),
          handler: "CacheFirst",
          options: {
            cacheName: "map-tiles",
            expiration: { maxEntries: 1500, maxAgeSeconds: 30 * 86400, purgeOnQuotaError: true },
            cacheableResponse: { statuses: [0, 200] },
          },
        }],
      },
    }),
  ],
  server: {
    host: true,
    proxy: { "/api": { target: api, ws: true } },
  },
  test: { environment: "jsdom" },
});
