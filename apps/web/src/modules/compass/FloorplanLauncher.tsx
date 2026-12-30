import { useCallback, useEffect, useRef } from "react";
import { Icon } from "../../core/Icon";
import { FloorplanViewer } from "./FloorplanViewer";
import type { CompassNow } from "./types";

type Lockable = ScreenOrientation & { lock?: (o: "landscape") => Promise<void> };

/**
 * Android can turn the screen itself, but only in full screen. iPhones can't, and there (or if this is refused)
 * the viewer turns its content instead. Resolves to whether full screen was entered here and must be left again.
 */
async function turnScreen(): Promise<boolean> {
  const o = window.screen.orientation as Lockable | undefined;
  if (!o?.lock || !document.documentElement.requestFullscreen || document.fullscreenElement || !matchMedia("(pointer: coarse)").matches) return false;
  try { await document.documentElement.requestFullscreen({ navigationUI: "hide" }); } catch { return false; }
  try { await o.lock("landscape"); } catch { /* full screen alone is fine: the content is turned */ }
  return true;
}

/** The phone's floor plan tile: one wide button that opens the plan over the whole screen. */
export function FloorplanLauncher({ data, open, setOpen }: { data: CompassNow | undefined; open: boolean; setOpen: (v: boolean) => void }) {
  const card = useRef<HTMLButtonElement>(null);
  const place = useRef(0); // where the tile was on the screen, to put it back there
  const turned = useRef<Promise<boolean> | null>(null);

  const leaveFullscreen = useCallback(() => {
    void turned.current?.then((mine) => { if (mine && document.fullscreenElement) void document.exitFullscreen().catch(() => undefined); });
    turned.current = null;
  }, []);
  useEffect(() => leaveFullscreen, [leaveFullscreen]); // also when a link in the viewer leads to another page

  const show = () => {
    place.current = card.current!.getBoundingClientRect().top;
    turned.current = turnScreen();
    setOpen(true);
  };
  const close = useCallback(() => {
    leaveFullscreen();
    setOpen(false);
    const back = () => { if (card.current) window.scrollBy(0, card.current.getBoundingClientRect().top - place.current); };
    requestAnimationFrame(() => { back(); card.current?.focus({ preventScroll: true }); });
    // Leaving full screen lays the page out once more.
    window.addEventListener("resize", back, { once: true });
    setTimeout(() => window.removeEventListener("resize", back), 800);
  }, [leaveFullscreen, setOpen]);

  return (
    <>
      <button ref={card} type="button" className="tile cc-card fpl" disabled={!data} aria-haspopup="dialog" onClick={show}>
        <span className="fpl-icon"><Icon name="floorplan" size={26} /></span>
        <span className="fpl-text"><strong>Floor Plan</strong><span className="small muted">View and control your RV</span></span>
        <Icon name="expand" size={22} />
      </button>
      {open && data?.floorplan && <FloorplanViewer data={data} onClose={close} />}
    </>
  );
}
