import { useState } from "react";
import { api, errorMessage } from "../../core/api";
import type { SearchResult } from "./types";

/** Find coordinates for an address or place name (OpenStreetMap). Needs the internet. */
export function PlaceSearch({ initial = "", onPick }: { initial?: string; onPick: (r: SearchResult) => void }) {
  const [q, setQ] = useState(initial);
  const [results, setResults] = useState<SearchResult[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const run = async () => {
    setBusy(true);
    setError(null);
    try {
      setResults(await api<SearchResult[]>(`/api/location/search?q=${encodeURIComponent(q)}`));
    } catch (err) {
      setError(errorMessage(err));
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="place-search">
      <div className="row">
        <input className="grow" value={q} placeholder="Address or place name" onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); if (q.trim().length >= 3) run(); } }} />
        <button type="button" disabled={busy || q.trim().length < 3} onClick={run}>{busy ? "Finding…" : "Find on map"}</button>
      </div>
      {error && <p className="error small">{error}</p>}
      {results && results.length === 0 && <p className="muted small">Nothing found, even without the house number or ZIP. Try the campground's name with the town and state.</p>}
      {results && results[0]?.approximate && (
        <p className="small approx">
          {results[0].approximate === "street"
            ? "The exact house number isn't on the map, so these are on the street. Pick one, then fine-tune the coordinates if needed."
            : "Only the town was found. Pick it, then fine-tune the coordinates, or try the campground's name."}
        </p>
      )}
      {results && results.length > 0 && (
        <ul className="search-results">
          {results.map((r) => (
            <li key={`${r.latitude},${r.longitude}`}>
              <button type="button" className="link" onClick={() => { onPick(r); setResults(null); }}>{r.label}</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
