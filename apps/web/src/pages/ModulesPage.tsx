import { Link } from "react-router-dom";
import { useEffect, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, errorMessage, post, put } from "../core/api";
import { useModules } from "../core/hooks";
import type { ModuleInfo } from "../core/types";
import { AnnouncementsSettingsEditor } from "../modules/announcements/AnnouncementsSettings";
import { CameraListSettings } from "../modules/cameras/CamerasSettings";
import { OutletsSettingsEditor } from "../modules/outlets/OutletsSettings";
import { SonosSettingsEditor } from "../modules/sonos/SonosSettings";
import { CompassSettings } from "../modules/compass/CompassSettings";
import { RecipientsSettings } from "../modules/email_reports/RecipientsSettings";
import { HAPanel } from "../modules/homeassistant/HAPanel";
import { PropaneSettings } from "../modules/propane/PropaneSettings";
import { RvInfoSettings } from "../modules/rv_info/RvInfoEditor";
import { ShoppingListsSettings } from "../modules/shopping/ShoppingSettings";
import { TbbSettings } from "../modules/tbb_power/TbbSettings";
import { AwningsSettings } from "../modules/awnings/AwningsSettings";
import { WaterSettings } from "../modules/water/WaterSettings";
import { NearbySettings } from "../modules/unifi/NearbySettings";
import { PageHeader } from "../core/PageHeader";

/** Modules whose settings need more than the generic form. */
const CUSTOM_SETTINGS: Record<string, (m: ModuleInfo) => ReactNode> = {
  homeassistant: (m) => <><ModuleSettings module={m} /><HAPanel /></>,
  propane: () => <PropaneSettings />,
  rv_info: () => <RvInfoSettings />,
  tbb_power: () => <TbbSettings />,
  awnings: () => <AwningsSettings />,
  water: () => <WaterSettings />,
  compass: () => <CompassSettings />,
  unifi: (m) => <><ModuleSettings module={m} /><NearbySettings /></>,
  shopping: (m) => <><ModuleSettings module={m} /><ShoppingListsSettings /></>,
  cameras: (m) => <><ModuleSettings module={m} /><CameraListSettings /></>,
  outlets: (m) => <><ModuleSettings module={m} /><OutletsSettingsEditor /></>,
  announcements: (m) => <><ModuleSettings module={m} /><AnnouncementsSettingsEditor /></>,
  email_reports: (m) => <><ModuleSettings module={m} /><RecipientsSettings /></>,
  presence: () => <p><Link to="/settings/presence" className="button-link">Open Settings › Presence</Link></p>,
  notifications: () => <p><Link to="/settings/notifications" className="button-link">Open Settings › Notifications</Link></p>,
  atlas: () => <p><Link to="/settings/atlas" className="button-link">Open Settings › Atlas</Link></p>,
  sonos: (m) => <><ModuleSettings module={m} /><SonosSettingsEditor /></>,
};

export function ModulesPage() {
  const modules = useModules();
  const qc = useQueryClient();
  const [error, setError] = useState<string | null>(null);
  const [confirm, setConfirm] = useState<{ id: string; dependents: string[] } | null>(null);
  const [open, setOpen] = useState<string | null>(() => window.location.hash.slice(1) || null);
  useEffect(() => {
    if (open && modules.data) document.getElementById(`module-${open}`)?.scrollIntoView({ block: "start" });
    // Only on first load, for links such as /settings/modules#propane.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [Boolean(modules.data)]);

  const toggle = useMutation({
    mutationFn: ({ id, enable, cascade }: { id: string; enable: boolean; cascade?: boolean }) =>
      post<{ modules: ModuleInfo[] }>(`/api/modules/${id}/${enable ? "enable" : "disable"}${cascade ? "?cascade=true" : ""}`),
    onSuccess: (data) => {
      qc.setQueryData(["modules"], data.modules);
      setError(null);
      setConfirm(null);
    },
    onError: (err, vars) => {
      if (err instanceof ApiError && err.code === "required_by_enabled_modules") {
        setConfirm({ id: vars.id, dependents: err.detail.dependents as string[] });
      } else setError(errorMessage(err));
    },
  });

  const name = (id: string) => modules.data?.find((m) => m.id === id)?.name ?? id;
  const [order, setOrder] = useState<Order>(() => (localStorage.getItem(ORDER_KEY) === "az" ? "az" : "group"));
  const [filter, setFilter] = useState("");
  const pickOrder = (o: Order) => { setOrder(o); localStorage.setItem(ORDER_KEY, o); };
  const groups = groupModules(modules.data ?? [], order, filter);

  return (
    <section>
      <PageHeader title="Module manager" />
      <p className="muted">Turning a module off hides it and stops its background work. Its data and settings are kept and come back when you turn it on again.</p>
      {error && <p className="error">{error}</p>}
      {confirm && (
        <div className="tile notice-box" role="alertdialog">
          <p>
            <strong>{name(confirm.id)}</strong> is needed by {confirm.dependents.map(name).join(", ")}. Turn all of them off? Their data is kept.
          </p>
          <div className="row">
            <button onClick={() => setConfirm(null)}>Cancel</button>
            <button className="danger" onClick={() => toggle.mutate({ id: confirm.id, enable: false, cascade: true })}>Turn all off</button>
          </div>
        </div>
      )}
      <div className="row module-tools">
        <input className="grow" type="search" placeholder="Find a module" aria-label="Find a module" value={filter} onChange={(e) => setFilter(e.target.value)} />
        <div className="row" role="group" aria-label="Order">
          <button type="button" className={`chip ${order === "group" ? "on" : ""}`} aria-pressed={order === "group"} onClick={() => pickOrder("group")}>By group</button>
          <button type="button" className={`chip ${order === "az" ? "on" : ""}`} aria-pressed={order === "az"} onClick={() => pickOrder("az")}>A–Z</button>
        </div>
      </div>
      {groups.length === 0 && <p className="muted">No module matches “{filter}”.</p>}
      {groups.map(([group, list]) => (
      <div key={group || "all"}>
      {group && <h3 className="module-group-title">{group.toUpperCase()}</h3>}
      <div className="tile list">
        {list.map((m) => (
          <div key={m.id} id={`module-${m.id}`} className="list-item">
            <div className="row">
              <div className="grow">
                <strong>{m.name}</strong> {m.is_app && <span className="badge">App</span>}
                <div className="muted small">{m.description}</div>
                {m.depends_on.length > 0 && <div className="muted small">Needs: {m.depends_on.map(name).join(", ")}</div>}
                {m.health !== "unknown" && (
                  <div className={`small ${m.health === "ok" ? "good" : "notice"}`}>Health: {m.health}{m.health_detail ? ` · ${m.health_detail}` : ""}</div>
                )}
              </div>
              {m.has_settings && <button onClick={() => setOpen(open === m.id ? null : m.id)}>Settings</button>}
              <label className="switch">
                <input
                  type="checkbox"
                  role="switch"
                  aria-label={`${m.name} enabled`}
                  checked={m.enabled}
                  disabled={toggle.isPending}
                  onChange={(e) => toggle.mutate({ id: m.id, enable: e.target.checked })}
                />
                <span>{m.enabled ? "On" : "Off"}</span>
              </label>
            </div>
            {open === m.id && (CUSTOM_SETTINGS[m.id] ? CUSTOM_SETTINGS[m.id](m) : <ModuleSettings module={m} />)}
          </div>
        ))}
      </div>
      </div>
      ))}
    </section>
  );
}

type Order = "group" | "az";
const ORDER_KEY = "rvcc.modules.order";

/** Modules A–Z, either in one list or in groups (Apps first, Other last, the rest A–Z). */
export function groupModules(all: ModuleInfo[], order: Order, filter = ""): [string, ModuleInfo[]][] {
  const f = filter.trim().toLowerCase();
  const list = all.filter((m) => !f || m.name.toLowerCase().includes(f) || m.description.toLowerCase().includes(f))
    .sort((a, b) => a.name.localeCompare(b.name));
  if (list.length === 0) return [];
  if (order === "az") return [["", list]];
  const by = new Map<string, ModuleInfo[]>();
  for (const m of list) {
    const g = m.category || "Other";
    by.set(g, [...(by.get(g) ?? []), m]);
  }
  const rank = (g: string) => (g === "Apps" ? 0 : g === "Other" ? 2 : 1);
  return [...by.entries()].sort(([a], [b]) => rank(a) - rank(b) || a.localeCompare(b));
}

interface SettingsPayload {
  values: Record<string, unknown>;
  schema: { properties: Record<string, { title?: string; type?: string; anyOf?: { type?: string; format?: string }[]; format?: string; description?: string; enum?: string[]; ui_hidden?: boolean }> } | null;
  secret_fields: string[];
}

/** Modules with a read-only "raw device data" endpoint, for fine-tuning real integrations. */
const DIAGNOSTICS: Record<string, string> = { network: "/api/network/diagnostics" };

function ModuleSettings({ module }: { module: ModuleInfo }) {
  const qc = useQueryClient();
  const settings = useQuery<SettingsPayload>({ queryKey: ["module-settings", module.id], queryFn: () => api(`/api/modules/${module.id}/settings`) });
  const [draft, setDraft] = useState<Record<string, unknown>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [diag, setDiag] = useState<string | null>(null);
  const loadDiag = async () => {
    try {
      setDiag(JSON.stringify(await api(DIAGNOSTICS[module.id]), null, 2));
    } catch (err) {
      setMessage(errorMessage(err));
    }
  };

  const save = useMutation({
    mutationFn: () => put<SettingsPayload>(`/api/modules/${module.id}/settings`, draft),
    onSuccess: (data) => {
      qc.setQueryData(["module-settings", module.id], data);
      setDraft({});
      setMessage("Saved.");
    },
    onError: (err) => setMessage(errorMessage(err)),
  });
  const test = useMutation({
    mutationFn: () => post<{ ok: boolean; detail: string }>(`/api/modules/${module.id}/test`),
    onSuccess: (r) => {
      setMessage(`${r.ok ? "Connection OK" : "Connection failed"}: ${r.detail}`);
      qc.invalidateQueries({ queryKey: ["modules"] });
    },
    onError: (err) => setMessage(errorMessage(err)),
  });

  if (!settings.data?.schema) return <p className="muted">Loading settings…</p>;
  const props = settings.data.schema.properties;

  return (
    <form className="settings" onSubmit={(e) => { e.preventDefault(); save.mutate(); }}>
      {Object.entries(props).map(([key, spec]) => {
        const type = spec.type ?? spec.anyOf?.find((t) => t.type !== "null")?.type ?? "string";
        if (type === "array" || type === "object" || spec.ui_hidden) return null;
        const secret = settings.data!.secret_fields.includes(key);
        const value = key in draft ? draft[key] : settings.data!.values[key];
        if (type === "boolean")
          return (
            <label key={key} className="check">
              <input type="checkbox" checked={Boolean(value)} onChange={(e) => setDraft({ ...draft, [key]: e.target.checked })} />
              <span>{spec.title ?? key}</span>
            </label>
          );
        if (spec.enum)
          return (
            <label key={key} className="field">
              <span>{spec.title ?? key}</span>
              <select value={String(value ?? "")} onChange={(e) => setDraft({ ...draft, [key]: e.target.value })}>
                {spec.enum.map((o) => <option key={o} value={o}>{o}</option>)}
              </select>
            </label>
          );
        const nullable = spec.anyOf?.some((t) => t.type === "null") ?? false;
        const numeric = type === "integer" || type === "number";
        return (
          <label key={key} className="field">
            <span>{spec.title ?? key}{secret && " (secret)"}</span>
            <input
              type={secret ? "password" : numeric ? "number" : "text"}
              step={type === "number" ? "any" : undefined}
              value={value == null ? "" : String(value)}
              onChange={(e) => {
                const raw = e.target.value;
                const v = raw === "" && nullable ? null : numeric ? Number(raw) : raw;
                setDraft({ ...draft, [key]: v });
              }}
            />
            {spec.description && <small className="muted">{spec.description}</small>}
          </label>
        );
      })}
      {message && <p className="small">{message}</p>}
      {diag && (
        <div>
          <p className="muted small">Raw answers from the device, with SIM, phone and MAC details hidden. Copy this if an integration shows wrong values.</p>
          <pre className="diag">{diag}</pre>
          <button type="button" onClick={() => navigator.clipboard?.writeText(diag)}>Copy</button>
        </div>
      )}
      <div className="row">
        {module.can_test_connection && <button type="button" onClick={() => test.mutate()}>Test connection</button>}
        {DIAGNOSTICS[module.id] && <button type="button" onClick={() => loadDiag()}>Show raw device data</button>}
        <button className="primary" disabled={Object.keys(draft).length === 0 || save.isPending}>Save settings</button>
      </div>
    </form>
  );
}
