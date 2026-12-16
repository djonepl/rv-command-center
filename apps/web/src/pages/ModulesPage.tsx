import { useEffect, useState, type ReactNode } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, ApiError, errorMessage, post, put } from "../core/api";
import { useModules } from "../core/hooks";
import type { ModuleInfo } from "../core/types";
import { AnnouncementsSettingsEditor } from "../modules/announcements/AnnouncementsSettings";
import { CameraListSettings } from "../modules/cameras/CamerasSettings";
import { OutletsSettingsEditor } from "../modules/outlets/OutletsSettings";
import { CompassSettings } from "../modules/compass/CompassSettings";
import { HAPanel } from "../modules/homeassistant/HAPanel";
import { PropaneSettings } from "../modules/propane/PropaneSettings";
import { ShoppingListsSettings } from "../modules/shopping/ShoppingSettings";
import { TbbSettings } from "../modules/tbb_power/TbbSettings";
import { NearbySettings } from "../modules/unifi/NearbySettings";
import { PageHeader } from "../core/PageHeader";

/** Modules whose settings need more than the generic form. */
const CUSTOM_SETTINGS: Record<string, (m: ModuleInfo) => ReactNode> = {
  homeassistant: (m) => <><ModuleSettings module={m} /><HAPanel /></>,
  propane: () => <PropaneSettings />,
  tbb_power: () => <TbbSettings />,
  compass: () => <CompassSettings />,
  unifi: (m) => <><ModuleSettings module={m} /><NearbySettings /></>,
  shopping: (m) => <><ModuleSettings module={m} /><ShoppingListsSettings /></>,
  cameras: (m) => <><ModuleSettings module={m} /><CameraListSettings /></>,
  outlets: (m) => <><ModuleSettings module={m} /><OutletsSettingsEditor /></>,
  announcements: (m) => <><ModuleSettings module={m} /><AnnouncementsSettingsEditor /></>,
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
  const sorted = [...(modules.data ?? [])].sort((a, b) => Number(b.is_app) - Number(a.is_app) || a.name.localeCompare(b.name));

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
      <div className="tile list">
        {sorted.map((m) => (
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
    </section>
  );
}

interface SettingsPayload {
  values: Record<string, unknown>;
  schema: { properties: Record<string, { title?: string; type?: string; anyOf?: { type?: string; format?: string }[]; format?: string; description?: string; enum?: string[] }> } | null;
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
        if (type === "array" || type === "object") return null;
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
