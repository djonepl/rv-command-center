import { useEffect, useState } from "react";
import { NavLink, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useLogout } from "./useLogout";
import { useModules, useSystemInfo } from "./hooks";
import { Icon } from "./Icon";
import { useRealtime } from "./realtime";
import { atLeast, type ModuleInfo, type User } from "./types";
import { modulePages } from "../modules";
import { Kiosk, useKioskReturn } from "../modules/control_center/Kiosk";
import { AlertBell } from "../modules/control_center/AlertBell";
import { LightingRegistryPage } from "../modules/compass/LightingRegistry";
import { SmartDevicesSettings } from "../modules/smart_devices/SensorsPage";
import { AtlasPage } from "../modules/atlas/AtlasPage";
import { NotificationSettings } from "../modules/notifications/NotificationSettings";
import { PresenceSettings } from "../modules/presence/PresenceSettings";
import { Notices } from "../modules/notifications/Notices";
import { ErrorBoundary } from "./ErrorBoundary";
import { AtlasChat } from "../modules/atlas/chat/AtlasChat";
import { ModulesPage } from "../pages/ModulesPage";
import { UsersPage } from "../pages/UsersPage";
import { AccountPage, AuditPage } from "../pages/AccountPages";
import type { Theme } from "./theme";

interface NavItem { id: string; label: string; path: string; icon: string; section?: "settings" }

function navFor(user: User, modules: ModuleInfo[]): NavItem[] {
  const fromModules = modules
    .filter((m) => m.enabled)
    .sort((a, b) => Number(b.is_app) - Number(a.is_app))
    .flatMap((m) => m.nav.filter((n) => atLeast(user.role, n.min_role)));
  const settings: NavItem[] = atLeast(user.role, "admin")
    ? [
        { id: "modules", label: "Modules", path: "/settings/modules", icon: "modules", section: "settings" },
        ...(modules.some((m) => m.id === "compass" && m.enabled)
          ? [{ id: "lighting-settings", label: "Lighting", path: "/settings/lighting", icon: "bulb", section: "settings" as const }] : []),
        ...(modules.some((m) => m.id === "smart_devices" && m.enabled)
          ? [{ id: "devices-settings", label: "Devices", path: "/settings/devices", icon: "sensor", section: "settings" as const }] : []),
        ...(modules.some((m) => m.id === "atlas" && m.enabled)
          ? [{ id: "atlas-settings", label: "Atlas", path: "/settings/atlas", icon: "speaker", section: "settings" as const }] : []),
        ...(modules.some((m) => m.id === "presence" && m.enabled)
          ? [{ id: "presence-settings", label: "Presence", path: "/settings/presence", icon: "home", section: "settings" as const }] : []),
        ...(modules.some((m) => m.id === "notifications" && m.enabled)
          ? [{ id: "notifications-settings", label: "Notifications", path: "/settings/notifications", icon: "bell", section: "settings" as const }] : []),
        { id: "users", label: "Users", path: "/settings/users", icon: "users", section: "settings" },
        { id: "audit", label: "Audit", path: "/settings/audit", icon: "audit", section: "settings" },
      ]
    : [];
  return [...fromModules, ...settings, { id: "account", label: "Account", path: "/settings/account", icon: "account", section: "settings" }];
}

function NavLinks({ items, onPick }: { items: NavItem[]; onPick?: () => void }) {
  const main = items.filter((n) => !n.section);
  const settings = items.filter((n) => n.section === "settings");
  const link = (n: NavItem) => (
    <NavLink key={n.id} to={n.path} onClick={onPick} className={({ isActive }) => (isActive ? "active" : "")}>
      <Icon name={n.icon} /> <span>{n.label}</span>
    </NavLink>
  );
  return (
    <>
      {main.map(link)}
      {settings.length > 0 && <div className="nav-section">Settings</div>}
      {settings.map(link)}
    </>
  );
}

/** Phone navigation: the first few pages in the bottom bar, everything else (and sign out) behind "More". */
function BottomBar({ nav, user, onLogout }: { nav: NavItem[]; user: User; onLogout: () => void }) {
  const [open, setOpen] = useState(false);
  const location = useLocation();
  useEffect(() => setOpen(false), [location.pathname]);
  useEffect(() => {
    if (!open) return;
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setOpen(false); };
    document.addEventListener("keydown", esc);
    return () => document.removeEventListener("keydown", esc);
  }, [open]);
  const shown = nav.filter((n) => !n.section).slice(0, 4);
  const rest = nav.filter((n) => !shown.includes(n));
  const restActive = rest.some((n) => location.pathname.startsWith(n.path));
  return (
    <>
      <nav className="bottombar">
        {shown.map((n) => (
          <NavLink key={n.id} to={n.path} className={({ isActive }) => (isActive ? "active" : "")}>
            <Icon name={n.icon} />
            <span>{n.label}</span>
          </NavLink>
        ))}
        <button type="button" className={`bottombar-more ${open || restActive ? "active" : ""}`} aria-expanded={open} onClick={() => setOpen(!open)}>
          <Icon name="more" />
          <span>More</span>
        </button>
      </nav>
      {open && (
        <div className="more-sheet-backdrop" onClick={() => setOpen(false)}>
          <div className="more-sheet" role="dialog" aria-label="All pages" onClick={(e) => e.stopPropagation()}>
            <div className="more-sheet-head">
              <strong className="grow">All pages</strong>
              <button type="button" className="icon-button" aria-label="Close" onClick={() => setOpen(false)}><Icon name="close" size={20} /></button>
            </div>
            <nav className="more-sheet-nav"><NavLinks items={rest} /></nav>
            <div className="more-sheet-foot">
              <span className="muted small grow">{user.display_name}</span>
              <button type="button" onClick={onLogout}>Sign out</button>
            </div>
          </div>
        </div>
      )}
    </>
  );
}

function ConnectionBadge() {
  const { connection, lastContact } = useRealtime();
  const label = connection === "online" ? "Connected" : connection === "connecting" ? "Connecting…" : "Disconnected";
  return (
    <span className={`badge conn-${connection}`} title={lastContact ? `Last contact ${lastContact.toLocaleTimeString()}` : undefined}>
      ● {label}
    </span>
  );
}

function DisabledNotice({ module }: { module: ModuleInfo | undefined }) {
  return (
    <section className="tile">
      <h1>{module?.name ?? "Module"} is turned off</h1>
      <p className="muted">An admin can turn it back on under Modules. Its data has been kept.</p>
    </section>
  );
}

export function Shell({ user, theme, setTheme }: { user: User; theme: Theme; setTheme: (t: Theme) => void }) {
  const modules = useModules();
  const info = useSystemInfo();
  const { connection } = useRealtime();
  const location = useLocation();
  const list = modules.data ?? [];
  const nav = navFor(user, list);
  const home = nav[0]?.path ?? "/settings/account";
  useKioskReturn(location.pathname);

  const logout = useLogout();

  const ccEnabled = list.find((m) => m.id === "control_center")?.enabled;
  const atlas = list.find((m) => m.id === "atlas")?.enabled;
  if (location.pathname.startsWith("/kiosk") && ccEnabled) return <><Kiosk /><ErrorBoundary fallback={null}><Notices /></ErrorBoundary>{atlas && <ErrorBoundary fallback={null}><AtlasChat wall /></ErrorBoundary>}</>;

  return (
    <div className="shell">
      <aside className="sidebar">
        <div className="brand">
          <small className="muted">LOCAL RV PLATFORM{info.data?.demo_mode ? " · DEMO" : ""}</small>
          <strong>RV Command Center</strong>
        </div>
        <nav>
          <NavLinks items={nav} />
        </nav>
        <div className="sidebar-foot">
          <span className="muted small">{user.display_name}</span>
          <button onClick={logout}>Sign out</button>
        </div>
      </aside>
      <div className="content">
        <header className="topbar">
          <strong className="mobile-only">RV Command Center</strong>
          <span className="grow" />
          <AlertBell />
          {info.data?.demo_mode && <span className="badge demo">Demo</span>}
          <ConnectionBadge />
        </header>
        {connection === "offline" && (
          <div className="banner" role="status">
            The RV server is unreachable. You are seeing the last loaded data, and changes cannot be saved until the connection returns.
          </div>
        )}
        <main>
          {modules.isLoading ? (
            <p className="muted">Loading…</p>
          ) : (
            <ErrorBoundary resetKey={location.pathname + location.search}><Routes>
              <Route path="/" element={<Navigate to={home} replace />} />
              {Object.entries(modulePages).flatMap(([id, pages]) => {
                const mod = list.find((m) => m.id === id);
                return pages.map((p) => (
                  <Route key={p.path} path={`${p.path}/*`} element={mod?.enabled ? p.element : <DisabledNotice module={mod} />} />
                ));
              })}
              {atLeast(user.role, "admin") && (
                <>
                  <Route path="/settings/modules" element={<ModulesPage />} />
                  <Route path="/settings/lighting" element={list.find((m) => m.id === "compass")?.enabled ? <LightingRegistryPage /> : <DisabledNotice module={list.find((m) => m.id === "compass")} />} />
                  <Route path="/settings/devices" element={list.find((m) => m.id === "smart_devices")?.enabled ? <SmartDevicesSettings /> : <DisabledNotice module={list.find((m) => m.id === "smart_devices")} />} />
                  <Route path="/settings/atlas" element={list.find((m) => m.id === "atlas")?.enabled ? <AtlasPage /> : <DisabledNotice module={list.find((m) => m.id === "atlas")} />} />
                  <Route path="/settings/presence" element={list.find((m) => m.id === "presence")?.enabled ? <PresenceSettings /> : <DisabledNotice module={list.find((m) => m.id === "presence")} />} />
                  <Route path="/settings/notifications" element={list.find((m) => m.id === "notifications")?.enabled ? <NotificationSettings /> : <DisabledNotice module={list.find((m) => m.id === "notifications")} />} />
                  <Route path="/settings/users" element={<UsersPage />} />
                  <Route path="/settings/audit" element={<AuditPage />} />
                </>
              )}
              <Route path="/settings/account" element={<AccountPage theme={theme} setTheme={setTheme} />} />
              <Route path="*" element={<p className="muted">Nothing at {location.pathname}.</p>} />
            </Routes></ErrorBoundary>
          )}
        </main>
      </div>
      <BottomBar nav={nav} user={user} onLogout={logout} />
      <ErrorBoundary fallback={null}><Notices /></ErrorBoundary>
      {atlas && <ErrorBoundary fallback={null}><AtlasChat /></ErrorBoundary>}
    </div>
  );
}
