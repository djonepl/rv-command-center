import { useCallback, useImperativeHandle, useLayoutEffect, useRef, useState, type PointerEvent as RPointerEvent, type ReactNode, type Ref } from "react";
import { unrotate, type Angle, type Point } from "../../core/rotation";
import { DOUBLE_TAP_SCALE, HOME, clamp, fit, originOf, zoomTo, type Size, type View } from "./planView";

const DRAG = 8; // px a finger may tremble before a tap becomes a drag
const DOUBLE_TAP_MS = 320;
const SETTLE_MS = 260;

export interface SurfaceHandle { reset: () => void }

/**
 * The floor plan under one or two fingers: pinch to zoom, drag to pan, double-tap to zoom in and back out.
 * The picture grows while the markers on it keep their size, because they are placed in % of the plane.
 * `angle` is how far the whole view is turned, so fingers are read in the plan's own directions.
 */
export function PlanSurface({ aspect, angle, handle, onPlan, children }: {
  aspect: number; angle: Angle; handle: Ref<SurfaceHandle>;
  /** The plan's size at the current zoom, told when a movement ends. */
  onPlan: (plan: Size, scale: number) => void; children: ReactNode;
}) {
  const area = useRef<HTMLDivElement>(null);
  const plane = useRef<HTMLDivElement>(null);
  const view = useRef<View>(HOME);
  const [size, setSize] = useState<Size>({ w: 0, h: 0 });
  const fingers = useRef(new Map<number, Point>());
  const start = useRef<{ view: View; at: Point; gap: number } | null>(null);
  const moved = useRef(false);
  const tap = useRef<{ t: number; at: Point } | null>(null);
  const settle = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const base = fit(size, aspect);

  const draw = (animate = false) => {
    const el = plane.current;
    if (!el || !size.w) return;
    const v = view.current, o = originOf(v, size, base);
    el.classList.toggle("fpv-ease", animate);
    el.style.width = `${base.w * v.scale}px`;
    el.style.height = `${base.h * v.scale}px`;
    el.style.transform = `translate(${o.x}px, ${o.y}px)`;
  };
  const tell = () => { if (size.w) onPlan({ w: base.w * view.current.scale, h: base.h * view.current.scale }, view.current.scale); };
  const show = (v: View, animate = false) => { view.current = v; draw(animate); if (animate) tell(); };

  // Layout sizes, which a CSS turn of the view does not change (unlike getBoundingClientRect).
  useLayoutEffect(() => {
    const el = area.current;
    if (!el) return;
    const measure = () => setSize((old) => (old.w === el.clientWidth && old.h === el.clientHeight ? old : { w: el.clientWidth, h: el.clientHeight }));
    measure();
    const ro = new ResizeObserver(measure);
    ro.observe(el);
    return () => { ro.disconnect(); clearTimeout(settle.current); };
  }, []);
  useLayoutEffect(() => { // another size (the phone was turned): same spot in the middle, same zoom
    fingers.current.clear();
    start.current = null;
    view.current = clamp(view.current, size, base);
    draw();
    tell();
  }, [size, aspect]); // eslint-disable-line react-hooks/exhaustive-deps

  useImperativeHandle(handle, () => ({ reset: () => show(HOME, true) }));

  const at = useCallback((e: { clientX: number; clientY: number }): Point => {
    const r = area.current!.getBoundingClientRect();
    return unrotate(e.clientX - r.left, e.clientY - r.top, r.width, r.height, angle);
  }, [angle]);

  /** Begin counting from the fingers that are down now. */
  const begin = () => {
    const p = [...fingers.current.values()];
    if (p.length === 0) { start.current = null; return; }
    const two = p.length > 1;
    start.current = {
      view: view.current,
      at: two ? { x: (p[0].x + p[1].x) / 2, y: (p[0].y + p[1].y) / 2 } : p[0],
      gap: two ? Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y) : 0,
    };
  };
  const drag = (id: number) => {
    moved.current = true;
    tap.current = null;
    // From here on the finger belongs to the plan: a light under it is neither switched nor "held".
    try { area.current?.setPointerCapture(id); } catch { /* the finger is already gone */ }
  };

  const down = (e: RPointerEvent) => {
    if (fingers.current.size === 0) moved.current = false;
    if (fingers.current.size >= 2) return;
    clearTimeout(settle.current);
    fingers.current.set(e.pointerId, at(e));
    begin();
    if (fingers.current.size === 2) [...fingers.current.keys()].forEach(drag);
  };
  const move = (e: RPointerEvent) => {
    if (!fingers.current.has(e.pointerId) || !start.current) return;
    fingers.current.set(e.pointerId, at(e));
    const p = [...fingers.current.values()], s = start.current;
    if (p.length > 1) {
      const mid = { x: (p[0].x + p[1].x) / 2, y: (p[0].y + p[1].y) / 2 };
      const gap = Math.hypot(p[0].x - p[1].x, p[0].y - p[1].y);
      show(zoomTo(s.view, s.view.scale * (gap / Math.max(1, s.gap)), s.at, mid, size, base));
      return;
    }
    if (!moved.current) {
      if (Math.hypot(p[0].x - s.at.x, p[0].y - s.at.y) < DRAG) return;
      drag(e.pointerId);
    }
    show(zoomTo(s.view, s.view.scale, s.at, p[0], size, base));
  };
  const up = (e: RPointerEvent) => {
    if (!fingers.current.delete(e.pointerId)) return;
    begin(); // one finger of a pinch may stay and go on panning
    if (fingers.current.size > 0) return;
    if (moved.current) { settle.current = setTimeout(tell, 60); return; }
    if (e.type !== "pointerup" || (e.target as Element).closest("button")) { tap.current = null; return; }
    const p = at(e), last = tap.current;
    if (last && e.timeStamp - last.t < DOUBLE_TAP_MS && Math.hypot(p.x - last.at.x, p.y - last.at.y) < 40) {
      tap.current = null;
      show(view.current.scale > 1.05 ? HOME : zoomTo(view.current, DOUBLE_TAP_SCALE, p, p, size, base), true);
    } else tap.current = { t: e.timeStamp, at: p };
  };

  return (
    <div ref={area} className="fpv-area" onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up}
      onClickCapture={(e) => { if (moved.current) { e.stopPropagation(); e.preventDefault(); } }}
      onWheel={(e) => { // a mouse or trackpad, in a narrow window
        const p = at(e);
        show(zoomTo(view.current, view.current.scale * Math.exp(-e.deltaY / 400), p, p, size, base));
        clearTimeout(settle.current);
        settle.current = setTimeout(tell, SETTLE_MS);
      }}>
      <div ref={plane} className="fpv-plane">{children}</div>
    </div>
  );
}
