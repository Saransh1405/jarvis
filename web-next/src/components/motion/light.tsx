import { motion } from "motion/react";
import { cn } from "@/lib/utils";
import { TIME } from "./system";

/** working: blue. asking: coral, only when Jarvis needs you. done: green. */
export type Mood = "working" | "asking" | "done";
const COLOR: Record<Mood, string> = { working: "var(--data)", asking: "var(--attention)", done: "var(--success)" };

/** Soft light behind the action. Its colour says whose turn it is. Plain gradients, because blur filters are slow on phones. */
export function Light({ mood, className }: { mood: Mood; className?: string }) {
  return (
    <div aria-hidden="true" className={cn("pointer-events-none absolute", className)}>
      {(Object.keys(COLOR) as Mood[]).map((m, i) => (
        <motion.div key={m} className="absolute inset-0" initial={{ opacity: 0 }} animate={{ opacity: m === mood ? 1 : 0 }} transition={{ duration: TIME.light, ease: "easeInOut" }}>
          <div className="size-full animate-drift" style={{ background: `radial-gradient(closest-side, color-mix(in oklab, ${COLOR[m]} var(--glow), transparent), transparent)`, animationDelay: `${i * -6}s` }} />
        </motion.div>
      ))}
    </div>
  );
}
