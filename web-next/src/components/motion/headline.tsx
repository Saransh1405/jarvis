import { motion } from "motion/react";
import { EASE, STEP } from "./system";

/** Each line rises word by word from behind its own edge. pause = seconds held between lines. */
export function Headline({ lines, pause = 0.3, className }: { lines: string[]; pause?: number; className?: string }) {
  return (
    <h1 className={className}>
      {lines.map((line, l) => (
        <span key={line} className="-mb-[0.14em] block overflow-clip pb-[0.14em]">
          {line.split(" ").map((word, w) => (
            <span key={w}>{w > 0 && " "}<motion.span className="inline-block" initial={{ y: "115%" }} animate={{ y: 0 }} transition={{ duration: 0.8, ease: EASE, delay: l * pause + w * STEP }}>{word}</motion.span></span>
          ))}{" "}
        </span>
      ))}
    </h1>
  );
}
