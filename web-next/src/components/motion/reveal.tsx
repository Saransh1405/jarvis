import { animate, inView, stagger, useReducedMotion } from "motion/react";
import { useLayoutEffect, useRef, type ReactNode } from "react";
import { EASE, STEP, TIME } from "./system";

/**
 * Brings content in as it's reached, once. With select, the matching parts arrive one after another.
 * It's only hidden while it's below the screen, so nothing waits on an animation and nothing is lost without one.
 */
export function Reveal({ children, select, y = 28, className }: { children: ReactNode; select?: string; y?: number; className?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const still = useReducedMotion();
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el || still || el.getBoundingClientRect().top < innerHeight * 0.92) return;
    const parts = select ? [...el.querySelectorAll<HTMLElement>(select)] : [el];
    const show = () => parts.forEach((p) => { p.style.removeProperty("opacity"); p.style.removeProperty("transform"); });
    parts.forEach((p) => { p.style.opacity = "0"; p.style.transform = `translateY(${y}px)`; });
    let playing: ReturnType<typeof animate> | undefined;
    const stop = inView(el, () => {
      playing = animate(parts, { opacity: [0, 1], transform: [`translateY(${y}px)`, "translateY(0px)"] }, { duration: TIME.enter, ease: EASE, delay: stagger(STEP) });
      void playing.finished.then(show);
    }, { margin: "0px 0px -10% 0px" });
    return () => { stop(); playing?.cancel(); show(); };
  }, [select, still, y]);
  return <div ref={ref} className={className}>{children}</div>;
}
