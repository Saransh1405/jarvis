import { Check } from "lucide-react";
import type { ReactNode } from "react";
import { PITCH, PLANS } from "@/data/constants";
import type { Plan, PlanId } from "@/data/types";
import { fileSize } from "@/lib/api";
import { inr } from "@/lib/format";
import { cn } from "@/lib/utils";

const ROWS: [string, (p: Plan) => string][] = [
  ["Messages a day", (p) => String(p.messages)], ["Web searches a day", (p) => String(p.searches)], ["Tasks a day", (p) => String(p.tasks)],
  ["Routines", (p) => String(p.routines)], ["Space for files", (p) => (p.space_mb ? fileSize(p.space_mb * 1e6) : "Not included")],
  ["Largest file", (p) => (p.file_mb ? `${p.file_mb} MB` : "Not included")], ["Pages in one message", (p) => (p.pages ? String(p.pages) : "Not included")],
  ["Images made", (p) => (p.images ? `${p.images} a month` : "Not included")],
  ["Recordings", (p) => (p.recording_minutes ? `${p.recording_minutes} minutes a month` : "Not included")],
  ["Longest recording", (p) => (p.longest_recording ? `${p.longest_recording} minutes` : "Not included")],
  ["Videos made", (p) => (p.videos ? `${p.videos} a month` : "Not included")],
  ["Browser", (p) => (p.browser_hours ? `${p.browser_hours} hours a month` : "Not included")],
];
const MAY_BE_OFF = ["Recordings", "Longest recording", "Videos made"];
/** The plans side by side. Each limit lines up, so they're easy to compare. */
export function PlanPicker({ plans = PLANS, current, action }: { plans?: Plan[]; current?: PlanId; action: (p: Plan) => ReactNode }) {
  // What this server doesn't have at all isn't worth a line in every plan.
  const rows = ROWS.filter(([k, v]) => !MAY_BE_OFF.includes(k) || plans.some((p) => v(p) !== "Not included"));
  return (
    <ul className={cn("grid gap-px overflow-hidden rounded-xl border bg-border", plans.length > 3 ? "lg:grid-cols-2" : "lg:grid-cols-3")}>
      {plans.map((p) => (
        <li key={p.id} className={cn("flex flex-col bg-card p-6", p.id === current && "bg-[color-mix(in_oklab,var(--selected)_45%,var(--card))]")}>
          <h3 className="flex items-center justify-between text-lg font-semibold">{p.name}{p.id === current && <span className="flex items-center gap-1.5 text-sm font-medium text-selected-foreground"><Check className="size-4" aria-hidden="true" />Your plan</span>}</h3>
          <p className="mt-1 text-muted-foreground lg:min-h-11">{PITCH[p.id]}</p>
          <p className="tnum mt-4 mb-5 text-2xl font-semibold tracking-[-0.022em]">{inr(p.price_inr)}{p.price_inr > 0 && <span className="text-sm font-normal tracking-normal text-muted-foreground"> a month</span>}</p>
          {action(p)}
          <dl className="mt-6 space-y-2">{rows.map(([k, v]) => <div key={k} className="flex justify-between gap-3"><dt className="text-muted-foreground">{k}</dt><dd className={cn("tnum text-right", v(p) === "Not included" && "text-muted-foreground")}>{v(p)}</dd></div>)}</dl>
        </li>
      ))}
    </ul>
  );
}
