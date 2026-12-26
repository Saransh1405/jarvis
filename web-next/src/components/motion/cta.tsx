import { motion, useMotionValue, useReducedMotion, useSpring } from "motion/react";
import type { ComponentProps, PointerEvent } from "react";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import { FOLLOW } from "./system";

const PULL = 0.12; // of the distance from the middle
/** A main button that leans towards the pointer and catches its light. Touch and keyboard get the plain button. */
export function Cta({ className, ...props }: ComponentProps<typeof Button>) {
  const still = useReducedMotion();
  const [mx, my] = [useMotionValue(0), useMotionValue(0)];
  const [x, y] = [useSpring(mx, FOLLOW), useSpring(my, FOLLOW)];
  const move = (e: PointerEvent<HTMLElement>) => {
    if (e.pointerType !== "mouse") return;
    const r = e.currentTarget.getBoundingClientRect();
    e.currentTarget.style.setProperty("--x", `${e.clientX - r.left}px`);
    e.currentTarget.style.setProperty("--y", `${e.clientY - r.top}px`);
    if (still) return;
    mx.set((e.clientX - r.left - r.width / 2) * PULL);
    my.set((e.clientY - r.top - r.height / 2) * PULL);
  };
  return (
    <motion.span className="inline-flex" style={{ x, y }} whileTap={{ scale: 0.98 }} onPointerMove={move} onPointerLeave={() => { mx.set(0); my.set(0); }}>
      <Button size="lg" {...props} className={cn("relative isolate overflow-hidden before:absolute before:inset-0 before:-z-1 before:bg-[radial-gradient(7rem_circle_at_var(--x,50%)_var(--y,50%),color-mix(in_oklab,var(--link)_34%,white_26%),transparent)] before:opacity-0 before:transition-opacity before:duration-300 hover:before:opacity-60 data-[variant=outline]:before:bg-[radial-gradient(7rem_circle_at_var(--x,50%)_var(--y,50%),color-mix(in_oklab,var(--link)_22%,transparent),transparent)]", className)} />
    </motion.span>
  );
}
