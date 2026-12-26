import { useSyncExternalStore } from "react";

/*
  Motion for the public pages. The signed-in app doesn't use this folder.
  Things settle into place and never bounce. Only opacity and transform move.
*/
export const EASE = [0.22, 0.9, 0.3, 1] as const; // --ease-out in styles.css
export const TIME = { state: 0.3, enter: 0.7, light: 0.9 } as const;
export const STEP = 0.07; // between things that arrive together
/** Follows the pointer closely, without overshooting. */
export const FOLLOW = { stiffness: 220, damping: 32, mass: 0.6 } as const;

export function useMedia(query: string): boolean {
  return useSyncExternalStore(
    (changed) => { const q = matchMedia(query); q.addEventListener("change", changed); return () => q.removeEventListener("change", changed); },
    () => matchMedia(query).matches,
  );
}
