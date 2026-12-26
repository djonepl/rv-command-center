import { useState } from "react";
import { Link } from "react-router-dom";
import { post } from "../../core/api";
import { ago } from "../control_center/format";
import { Switch } from "./AtlasPage";
import { usd, useAtlasAction, useAtlasSettings, useIntelligence } from "./data";
import type { AtlasSettings, Intelligence } from "./types";

const month = (m: string) => new Date(`${m}-15T12:00:00Z`).toLocaleDateString([], { month: "long", year: "numeric" });
const STATUS: Record<string, string> = { reserved: "Running", done: "Done", failed: "Failed", unknown: "Cut off" };

/** Optional phrase generation with OpenAI: the key, the model, and what it may cost. */
export function IntelligenceTab() {
  const [msg, setMsg] = useState<string | null>(null);
  const { settings: s, save, saving } = useAtlasSettings(setMsg);
  const q = useIntelligence();
  const i = q.data;
  const check = useAtlasAction((_: void) => post<{ ok: boolean; detail: string }>("/api/atlas/intelligence/test"), setMsg,
    (r) => setMsg(`${r.ok ? "Connection OK" : "Connection failed"}: ${r.detail}`));
  if (!s || !i) return <p className="muted">{q.isError ? "Not available." : "Loading…"}</p>;
  return (
    <>
      {msg && <p className="notice small" role="status">{msg}</p>}
      <div className="tile">
        <h3>OPENAI</h3>
        <p className="muted small">OpenAI can write new phrases for the library. Atlas doesn't need it to speak, and no announcement ever waits for it.
          OpenAI is told what kind of event it is, never readings, names, places or anything you typed.</p>
        <Switch label="Generate phrases with OpenAI" checked={s.ai_enabled} onChange={(v) => save({ ai_enabled: v })} />
        <Switch label="By itself for new kinds of events" hint="Up to five phrases for each new kind. You approve them before Atlas says them." checked={s.ai_auto} disabled={!s.ai_enabled} onChange={(v) => save({ ai_auto: v })} />
        {s.ai_enabled && i.blocked && <p className="notice small">{i.blocked.message}</p>}
        <ApiKey source={i.key_source} saving={saving} save={save} />
        <Model s={s} i={i} save={save} />
        <button type="button" disabled={check.isPending || !i.key_source} onClick={() => { setMsg(null); check.mutate(); }}>{check.isPending ? "Checking…" : "Test connection"}</button>
      </div>
      <Budget key={`${s.ai_monthly_budget_usd}/${s.ai_daily_requests}`} s={s} i={i} save={save} />
      <div className="tile">
        <h3>LAST REQUESTS</h3>
        {i.requests.length === 0 ? <p className="muted small">None yet.</p> : (
          <div className="ha-table-wrap"><table className="pt-table small">
            <thead><tr><th>When</th><th>Event</th><th>Model</th><th>Result</th><th>Cost</th></tr></thead>
            <tbody>{i.requests.map((r) => (
              <tr key={r.id}><td>{ago(r.at)}</td><td>{r.event}{r.trigger === "auto" && <span className="muted"> (by itself)</span>}</td><td>{r.model}</td>
                <td className={r.status === "failed" || r.status === "unknown" ? "notice" : undefined}>{STATUS[r.status] ?? r.status}{r.status === "done" ? `, ${r.templates} phrases` : ""}{r.error && <><br /><span className="muted">{r.error}</span></>}</td>
                <td>{r.exact ? usd(r.cost_usd) : `up to ${usd(r.cost_usd)}`}</td></tr>
            ))}</tbody></table></div>
        )}
      </div>
    </>
  );
}

function ApiKey({ source, saving, save }: { source: Intelligence["key_source"]; saving: boolean; save: (p: Partial<AtlasSettings>) => void }) {
  const [key, setKey] = useState("");
  if (source === "file") return <p className="small">API key: <span className="good">from the server's secret file</span></p>;
  return (
    <form className="field" onSubmit={(e) => { e.preventDefault(); save({ openai_api_key: key.trim() }); setKey(""); }}>
      <span>API key {source === "app" && <span className="good">(stored)</span>}</span>
      <div className="row"><input className="grow" type="password" autoComplete="off" aria-label="OpenAI API key" value={key} placeholder={source === "app" ? "Enter a new key to replace it" : "sk-…"} onChange={(e) => setKey(e.target.value)} />
        <button disabled={!key.trim() || saving}>Save key</button>
        {source === "app" && <button type="button" disabled={saving} onClick={() => save({ openai_api_key: null })}>Remove</button>}</div>
      <small className="muted">Kept on the server and never shown again. A secret file on the server is also possible, see docs/ATLAS.md.</small>
    </form>
  );
}

function Model({ s, i, save }: { s: AtlasSettings; i: Intelligence; save: (p: Partial<AtlasSettings>) => void }) {
  const known = i.known_models.map((m) => m.id);
  const [other, setOther] = useState(!known.includes(s.ai_model));
  const [name, setName] = useState(s.ai_model);
  const [input, setInput] = useState(String(i.price?.input ?? ""));
  const [output, setOutput] = useState(String(i.price?.output ?? ""));
  const priced = input !== "" && output !== "" && Number(input) >= 0 && Number(output) >= 0;
  return (
    <>
      <label className="at-setting"><span className="grow"><span>Model</span>
        <small className="muted">{i.price ? `$${i.price.input} in and $${i.price.output} out per million tokens${i.price.own ? " (your price)" : `, as of ${i.prices_as_of}`}` : "Price not known, so it can't be used yet."}</small></span>
        <select value={other ? "other" : s.ai_model} onChange={(e) => { if (e.target.value === "other") setOther(true); else { setOther(false); setName(e.target.value); save({ ai_model: e.target.value }); } }}>
          {i.known_models.map((m) => <option key={m.id} value={m.id}>{m.id}</option>)}<option value="other">Another model</option>
        </select></label>
      {other && (
        <form className="at-fields" onSubmit={(e) => { e.preventDefault(); save({ ai_model: name.trim(), ai_prices: { ...s.ai_prices, [name.trim()]: { input: Number(input), output: Number(output) } } }); }}>
          <label className="field"><span>Model name</span><input value={name} maxLength={79} onChange={(e) => setName(e.target.value)} /></label>
          <label className="field"><span>Price in, $ per million tokens</span><input type="number" min={0} step="any" value={input} onChange={(e) => setInput(e.target.value)} /></label>
          <label className="field"><span>Price out, $ per million tokens</span><input type="number" min={0} step="any" value={output} onChange={(e) => setOutput(e.target.value)} /></label>
          <button disabled={!name.trim() || !priced}>Use this model</button>
        </form>
      )}
    </>
  );
}

function Budget({ s, i, save }: { s: AtlasSettings; i: Intelligence; save: (p: Partial<AtlasSettings>) => void }) {
  const [budget, setBudget] = useState(String(s.ai_monthly_budget_usd));
  const [daily, setDaily] = useState(String(s.ai_daily_requests));
  const used = i.budget_usd > 0 ? Math.min(100, (i.spent_usd / i.budget_usd) * 100) : 100;
  const changed = Number(budget) !== s.ai_monthly_budget_usd || Number(daily) !== s.ai_daily_requests;
  return (
    <div className="tile">
      <h3>SPENDING, {month(i.month).toUpperCase()}</h3>
      <div className="bar" role="img" aria-label={`${usd(i.spent_usd)} of ${usd(i.budget_usd)} used`}><i style={{ width: `${used}%` }} /></div>
      <dl className="an-facts small">
        <div><dt>Used (estimate)</dt><dd>{usd(i.spent_usd)}</dd></div>
        <div><dt>Remaining</dt><dd>{usd(i.remaining_usd)}</dd></div>
        <div><dt>Requests this month</dt><dd>{i.requests_month}</dd></div>
        <div><dt>Requests today</dt><dd>{i.requests_today} of {i.daily_requests}</dd></div>
        <div><dt>Phrases generated</dt><dd>{i.generated_templates}</dd></div>
        <div><dt>Waiting for approval</dt><dd>{i.pending ? <Link to="?tab=library">{i.pending}</Link> : "None"}</dd></div>
        <div><dt>Last success</dt><dd>{ago(i.last_success_at)}</dd></div>
      </dl>
      {i.by_model.length > 0 && <p className="muted small">{i.by_model.map((m) => `${m.model}: ${m.requests} request${m.requests === 1 ? "" : "s"}, ${(m.input_tokens + m.output_tokens).toLocaleString()} tokens, ${usd(m.cost_usd)}`).join(" · ")}</p>}
      <form className="at-fields" onSubmit={(e) => { e.preventDefault(); save({ ai_monthly_budget_usd: Number(budget), ai_daily_requests: Math.round(Number(daily)) }); }}>
        <label className="field"><span>Monthly budget, $</span><input type="number" min={0} max={100} step="any" value={budget} onChange={(e) => setBudget(e.target.value)} /></label>
        <label className="field"><span>Requests per day at most</span><input type="number" min={0} max={500} value={daily} onChange={(e) => setDaily(e.target.value)} /></label>
        <button className="primary" disabled={!changed || budget === "" || daily === ""}>Save limits</button>
      </form>
      <p className="muted small">Before each request, the most it could cost is set aside. When that doesn't fit the budget, nothing is sent. A new month (UTC) starts at zero.
        The amounts are RVCC's own estimate, slightly on the high side; OpenAI's bill counts.</p>
    </div>
  );
}
