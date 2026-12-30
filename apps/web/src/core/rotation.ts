import { createContext, useContext } from "react";

/** Quarter turns, clockwise, that a full-screen view is drawn at. */
export type Angle = 0 | 90 | 180 | 270;
export interface Point { x: number; y: number }

/** How far the surrounding view is turned with CSS. Controls that read finger positions need it; 0 everywhere else. */
export const RotationContext = createContext<Angle>(0);
export const useRotation = () => useContext(RotationContext);

/** A point on the screen, measured from the top left corner of a box of `w` × `h` (as seen on the screen) that is turned by `angle`. */
export function unrotate(x: number, y: number, w: number, h: number, angle: Angle): Point {
  if (angle === 90) return { x: y, y: w - x };
  if (angle === 180) return { x: w - x, y: h - y };
  if (angle === 270) return { x: h - y, y: x };
  return { x, y };
}

/** Where a pointer is inside an element, in the element's own unturned directions, with its own width and height. */
export function pointIn(e: { clientX: number; clientY: number }, el: Element, angle: Angle): Point & { width: number; height: number } {
  const r = el.getBoundingClientRect();
  const side = angle === 90 || angle === 270;
  return { ...unrotate(e.clientX - r.left, e.clientY - r.top, r.width, r.height, angle), width: side ? r.height : r.width, height: side ? r.width : r.height };
}

/**
 * The turns the rotate button steps through, the automatic one first. A phone held upright gets the view on its
 * side, so it fills the long edge; a phone already held sideways needs no turn. Because this follows the screen's
 * real shape, turning the phone (or a browser that locks the orientation) never turns the view twice.
 */
export const turnsFor = (width: number, height: number): Angle[] => (height > width ? [90, 270, 0] : [0, 180]);
