// Keeps long-running screens (like the wall tablet in kiosk mode) on the current version.
// A kiosk never navigates, so without this it could run an old build for weeks after an update.
import { registerSW } from "virtual:pwa-register";

const CHECK_MS = 5 * 60 * 1000;
const RELOADED_FOR = "rvcc:reloaded-for";

export const appVersion = __APP_VERSION__;

async function serverVersion(): Promise<string | null> {
  try {
    const res = await fetch("/api/system/info", { cache: "no-store", credentials: "same-origin" });
    if (!res.ok) return null;
    return ((await res.json()) as { version?: string }).version ?? null;
  } catch {
    return null; // offline or server restarting: try again later
  }
}

export function startUpdateWatcher() {
  let registration: ServiceWorkerRegistration | undefined;
  const updateSW = registerSW({
    immediate: true,
    onRegisteredSW(_url, r) {
      registration = r;
    },
  });

  async function check() {
    const server = await serverVersion();
    if (!server || server === appVersion) {
      sessionStorage.removeItem(RELOADED_FOR);
      return;
    }
    // Reload at most once per server version, so a mismatch can never cause a reload loop.
    if (sessionStorage.getItem(RELOADED_FOR) === server) return;
    sessionStorage.setItem(RELOADED_FOR, server);
    try {
      await registration?.update();
    } catch {
      // ignore; the reload below still fetches a fresh index.html
    }
    await updateSW(true); // activates a waiting service worker and reloads the page
    window.location.reload();
  }

  void check();
  window.setInterval(check, CHECK_MS);
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") void check();
  });
}
