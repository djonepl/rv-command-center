import { useEffect, useRef } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import type { TripOverview } from "./types";

const COLORS = { track: "#72c5b3", straight: "#72c5b3", planned: "#e8c58b", now: "#73d6ad", stop: "#285d93", current: "#73d6ad" };

/** Tooltip content as a DOM node, so names typed by people are never read as HTML. */
function label(lines: string[]): HTMLElement {
  const el = document.createElement("div");
  lines.filter(Boolean).forEach((line, i) => {
    const row = document.createElement(i === 0 ? "strong" : "div");
    row.textContent = line;
    el.appendChild(row);
    if (i === 0) el.appendChild(document.createElement("br"));
  });
  return el;
}

const day = (iso: string) => new Date(iso).toLocaleDateString([], { month: "short", day: "numeric", year: "numeric" });
const planDay = (d: string) => {
  const [y, m, dd] = d.split("-").map(Number);
  return new Date(y, m - 1, dd).toLocaleDateString([], { month: "short", day: "numeric" });
};

/**
 * The trip map: places stayed, routes between them, the RV's position and planned stays.
 * Plain Leaflet with any {z}/{x}/{y} tile server (OpenStreetMap by default, no API key).
 * Without internet, cached tiles still show and the routes and stops are always drawn.
 */
export function TripMap({ data, compact = false, selectedId, onSelect, fitKey = "" }: {
  data: TripOverview; compact?: boolean; selectedId?: string | null; onSelect?: (id: string) => void; fitKey?: string;
}) {
  const box = useRef<HTMLDivElement>(null);
  const map = useRef<L.Map | null>(null);
  const tiles = useRef<L.TileLayer | null>(null);
  const layer = useRef<L.LayerGroup | null>(null);
  const fitted = useRef<string | null>(null);

  useEffect(() => {
    if (!box.current) return;
    const m = L.map(box.current, {
      zoomControl: !compact, scrollWheelZoom: !compact, attributionControl: true, worldCopyJump: true,
    }).setView([39.5, -98.35], 4);
    layer.current = L.layerGroup().addTo(m);
    map.current = m;
    // The container can change size after layout (cards, rotation); keep the map filling it.
    const ro = new ResizeObserver(() => m.invalidateSize());
    ro.observe(box.current);
    return () => {
      ro.disconnect();
      m.remove();
      map.current = null;
      tiles.current = null;
    };
  }, [compact]);

  const { tile_url, attribution, max_zoom } = data.map;
  useEffect(() => {
    const m = map.current;
    if (!m) return;
    tiles.current?.remove();
    tiles.current = L.tileLayer(tile_url, { attribution, maxZoom: max_zoom }).addTo(m);
  }, [tile_url, attribution, max_zoom, compact]);

  useEffect(() => {
    const m = map.current;
    const g = layer.current;
    if (!m || !g) return;
    g.clearLayers();
    const bounds: L.LatLngExpression[] = [];
    const weight = compact ? 3 : 4;

    for (const leg of data.legs) {
      const color = leg.kind === "planned" ? COLORS.planned : leg.in_progress ? COLORS.now : COLORS.track;
      L.polyline(leg.points, {
        color, weight: leg.kind === "track" ? weight : weight - 1, opacity: leg.kind === "straight" ? 0.65 : 0.9,
        dashArray: leg.kind === "planned" ? "8 8" : leg.kind === "straight" ? "2 7" : undefined, interactive: false,
      }).addTo(g);
      leg.points.forEach((p) => bounds.push(p));
    }

    for (const p of data.planned) {
      L.circleMarker([p.latitude, p.longitude], { radius: compact ? 5 : 7, color: COLORS.planned, weight: 2, fillOpacity: 0.15 })
        .bindTooltip(label([p.name, `${p.phase === "current" ? "Now" : "Planned"}: ${planDay(p.arrival_date)} to ${planDay(p.departure_date)}`]))
        .addTo(g);
      bounds.push([p.latitude, p.longitude]);
    }

    for (const s of data.stops) {
      const selected = s.id === selectedId;
      const mk = L.circleMarker([s.latitude, s.longitude], {
        radius: selected ? 10 : compact ? 5 : 7, color: "#fff", weight: selected ? 3 : 2,
        fillColor: s.current ? COLORS.current : COLORS.stop, fillOpacity: 1,
      }).bindTooltip(label([s.name, `${day(s.arrived_at)}${s.departed_at ? ` to ${day(s.departed_at)}` : " · here now"}`,
        s.nights ? `${s.nights} night${s.nights === 1 ? "" : "s"}` : ""]));
      if (onSelect) mk.on("click", () => onSelect(s.id));
      mk.addTo(g);
      bounds.push([s.latitude, s.longitude]);
    }

    const c = data.current;
    if (c) {
      L.circleMarker([c.latitude, c.longitude], { radius: compact ? 7 : 9, color: COLORS.now, weight: 3, fillColor: COLORS.now, fillOpacity: 0.5, className: "trip-now" })
        .bindTooltip(label(["The RV is here", c.place ?? ""])).addTo(g);
      bounds.push([c.latitude, c.longitude]);
    }

    // Fit the view once per range, not on every refresh, so a pan or zoom is not undone.
    const key = `${fitKey}|${compact}`;
    if (fitted.current !== key && bounds.length) {
      fitted.current = key;
      if (bounds.length === 1) m.setView(bounds[0], 11);
      else m.fitBounds(L.latLngBounds(bounds), { padding: [24, 24], maxZoom: 12 });
    }
  }, [data, compact, selectedId, onSelect, fitKey]);

  useEffect(() => {
    // Center on a place picked in the list.
    const s = data.stops.find((x) => x.id === selectedId);
    if (s && map.current) map.current.setView([s.latitude, s.longitude], Math.max(map.current.getZoom(), 10));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedId]);

  return <div ref={box} className={`trip-map ${compact ? "compact" : ""} ${data.map.dark_tiles ? "dark-tiles" : ""}`} />;
}
