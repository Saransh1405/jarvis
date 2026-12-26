import { motion } from "motion/react";
import { useEffect, useState } from "react";
import { cn } from "@/lib/utils";
import { EASE, TIME } from "./system";

/** Links to the page's sections. One marker slides to where you are, or to what you point at. */
export function SectionNav({ sections, className }: { sections: { id: string; label: string }[]; className?: string }) {
  const [here, setHere] = useState("");
  const [over, setOver] = useState("");
  useEffect(() => {
    const seen = new Set<string>();
    const watch = new IntersectionObserver((entries) => {
      for (const e of entries) if (e.isIntersecting) seen.add(e.target.id); else seen.delete(e.target.id);
      setHere(sections.find((s) => seen.has(s.id))?.id ?? "");
    }, { rootMargin: "-45% 0px -54% 0px" });
    for (const { id } of sections) { const el = document.getElementById(id); if (el) watch.observe(el); }
    return () => watch.disconnect();
  }, [sections]);
  const marked = over || here;
  return (
    <ul className={cn("flex items-center", className)} onPointerLeave={() => setOver("")}>
      {sections.map(({ id, label }) => (
        <li key={id}>
          <a href={`#${id}`} aria-current={here === id ? "location" : undefined} onPointerEnter={() => setOver(id)} className={cn("relative isolate flex h-10 items-center rounded-md px-3.5 font-medium text-muted-foreground transition-colors", marked === id && "text-foreground")}>
            {marked === id && <motion.span layoutId="section-mark" className="absolute inset-0 -z-1 rounded-md bg-secondary" initial={{ opacity: 0 }} animate={{ opacity: 1 }} transition={{ duration: TIME.state, ease: EASE }} />}
            {label}
          </a>
        </li>
      ))}
    </ul>
  );
}
