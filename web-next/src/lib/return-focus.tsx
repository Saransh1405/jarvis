import { useEffect, useRef, useState, type ReactNode, type RefObject } from "react";

type From = { el: HTMLElement | null; path: string };

/** Mounted with the panel, so its first render still sees what had the keyboard before the panel took it. */
function Remember({ to }: { to: RefObject<From | null> }) {
  const [from] = useState<From>(() => {
    const el = document.activeElement as HTMLElement | null;
    // A menu item disappears with its menu, so go back to the button that opened the menu.
    const opener = el?.closest('[role="menu"]')?.getAttribute("aria-labelledby");
    return { el: opener ? document.getElementById(opener) : el, path: location.pathname };
  });
  useEffect(() => void (to.current = from), [to, from]);
  return null;
}

/**
 * Our panels are opened from state, with no Radix trigger, and Radix then leaves the keyboard nowhere on close.
 * Spread `onCloseAutoFocus` on the content and render `remember` inside it.
 */
export function useReturnFocus(own?: (e: Event) => void): { remember: ReactNode; onCloseAutoFocus: (e: Event) => void } {
  const from = useRef<From | null>(null);
  return {
    remember: <Remember to={from} />,
    onCloseAutoFocus: (e) => {
      own?.(e);
      if (e.defaultPrevented || !from.current) return;
      const { el, path } = from.current;
      const moved = path !== location.pathname;
      if (!moved && el?.isConnected && el !== document.body) {
        e.preventDefault();
        el.focus({ preventScroll: true });
      } else if (moved || (el && !el.isConnected)) {
        // The screen changed or the row is gone: start inside the page, unless something there already took over.
        e.preventDefault();
        const now = document.activeElement;
        if (!now || now === document.body || !now.closest("main")) document.querySelector<HTMLElement>("main")?.focus({ preventScroll: true });
      }
    },
  };
}
