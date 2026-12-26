import type { PointerEvent, ReactNode } from "react";
import { cn } from "@/lib/utils";

/** A faint light under the pointer, across a group of cards. */
export function Spotlight({ children, className }: { children: ReactNode; className?: string }) {
  const move = (e: PointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    e.currentTarget.style.setProperty("--x", `${e.clientX - r.left}px`);
    e.currentTarget.style.setProperty("--y", `${e.clientY - r.top}px`);
  };
  return (
    <div onPointerMove={move} className={cn("group/spot relative", className)}>
      {children}
      <div aria-hidden="true" className="pointer-events-none absolute inset-0 rounded-[inherit] bg-[radial-gradient(22rem_circle_at_var(--x,50%)_var(--y,50%),color-mix(in_oklab,var(--data)_9%,transparent),transparent)] opacity-0 transition-opacity duration-500 [@media(hover:hover)]:group-hover/spot:opacity-100" />
    </div>
  );
}
