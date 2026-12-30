const WALL_KEY = "rvcc:wall-display";

/** Whether this browser is the wall display. Stored per device, not per account. */
export const isWallDisplay = () => localStorage.getItem(WALL_KEY) === "1";
export const setWallDisplay = (on: boolean) => (on ? localStorage.setItem(WALL_KEY, "1") : localStorage.removeItem(WALL_KEY));
