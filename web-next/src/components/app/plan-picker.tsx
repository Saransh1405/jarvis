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
  ["Browser", (p) => (p.browser_hours ? `${p.browser_hours} hours a month` : "Not included")],
];
/** The plans side by side. Each limit lines up, so they're easy to compare. */
export function PlanPicker({ plans = PLANS, current, action }: { plans?: Plan[]; current?: PlanId; action: (p: Plan) => ReactNode }) {
  return (
    <ul className="grid overflow-hidden rounded-xl border bg-card max-lg:divide-y lg:grid-cols-3 lg:divide-x">
      {plans.map((p) => (
        <li key={p.id} className={cn("flex flex-col p-6", p.id === current && "bg-selected/45")}>
          <h3 className="flex items-center justify-between text-lg font-semibold">{p.name}{p.id === current && <span className="flex items-center gap-1.5 text-sm font-medium text-selected-foreground"><Check className="size-4" aria-hidden="true" />Your plan</span>}</h3>
          <p className="mt-1 text-muted-foreground lg:min-h-11">{PITCH[p.id]}</p>
          <p className="tnum mt-4 mb-5 text-2xl font-semibold tracking-[-0.022em]">{inr(p.price_inr)}{p.price_inr > 0 && <span className="text-sm font-normal tracking-normal text-muted-foreground"> a month</span>}</p>
          {action(p)}
          <dl className="mt-6 space-y-2">{ROWS.map(([k, v]) => <div key={k} className="flex justify-between gap-3"><dt className="text-muted-foreground">{k}</dt><dd className={cn("tnum text-right", k === "Browser" && !p.browser_hours && "text-muted-foreground")}>{v(p)}</dd></div>)}</dl>
        </li>
      ))}
    </ul>
  );
}
