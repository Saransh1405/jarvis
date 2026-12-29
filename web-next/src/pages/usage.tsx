import { ChartNoAxesColumn } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { DataTable, type Column } from "@/components/app/data-table";
import { Pick } from "@/components/app/field";
import { EmptyState, Page, Section } from "@/components/app/page";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { planNow, updateSettings, useStore } from "@/data/store";
import type { Resource } from "@/data/types";
import type { UsageDay } from "@/lib/api";
import { inr, num, RATE, shortDate, stepName } from "@/lib/format";
import { cn } from "@/lib/utils";

const total = (d: UsageDay) => d.cost_usd * RATE;
const tokens = (d: UsageDay) => d.input_tokens + d.output_tokens;
const NEED: Resource[] = ["usage", "billing", "settings"];
const money = (n: number) => inr(Math.round(n * 100) / 100);
const COLUMNS: Column<UsageDay>[] = [
  { id: "date", header: "Day", value: (d) => d.date, cell: (d) => shortDate(d.date), className: "w-full" },
  { id: "calls", header: "Model calls", value: (d) => d.calls, cell: (d) => num(d.calls), className: "tnum text-right max-sm:hidden" },
  { id: "tokens", header: "Tokens", value: tokens, cell: (d) => num(tokens(d)), className: "tnum text-right max-sm:hidden" },
  { id: "total", header: "Cost", value: total, cell: (d) => <span className="font-medium">{money(total(d))}</span>, className: "tnum text-right" },
];

function Bars({ days }: { days: UsageDay[] }) {
  const [on, setOn] = useState<number | null>(null);
  const top = Math.max(5, Math.ceil(Math.max(...days.map(total)) / 5) * 5);
  const every = days.length > 14 ? 5 : days.length > 7 ? 2 : 1;
  const d = on === null ? null : days[on];
  return (
    <figure className="relative" role="img" aria-label={`Cost for each of the last ${days.length} days. The highest was ${money(Math.max(...days.map(total)))}. The same numbers are in the table below.`} onMouseLeave={() => setOn(null)}>
      <div className="relative ml-10 h-52">
        {[1, 0.5, 0].map((f) => <div key={f} className={cn("absolute inset-x-0 border-t", f === 0 && "border-input/60")} style={{ bottom: `${f * 100}%` }}><span className="tnum absolute -top-2.5 -left-10 text-xs text-muted-foreground">₹{f * top}</span></div>)}
        <div className="absolute inset-0 flex items-end">
          {days.map((x, i) => <div key={x.date} onMouseEnter={() => setOn(i)} onTouchStart={() => setOn(i)} className="flex h-full flex-1 items-end justify-center px-px"><div className={cn("w-full max-w-7 rounded-t-xs bg-data transition-opacity", on !== null && on !== i && "opacity-45")} style={{ height: `${(total(x) / top) * 100}%` }} /></div>)}
        </div>
        {d && on !== null && (
          <div className="pointer-events-none absolute bottom-full z-10 mb-1 w-40 rounded-md border bg-popover p-2.5 shadow-md" style={{ left: `${Math.min(82, Math.max(18, ((on + 0.5) / days.length) * 100))}%`, transform: "translateX(-50%)" }}>
            <p className="flex justify-between font-medium"><span>{shortDate(d.date)}</span><span className="tnum">{money(total(d))}</span></p>
            {([["Model calls", d.calls], ["Tokens", tokens(d)]] as const).map(([k, v]) => <p key={k} className="flex justify-between text-xs text-muted-foreground"><span>{k}</span><span className="tnum">{num(v)}</span></p>)}
          </div>
        )}
      </div>
      <div className="mt-2 ml-10 flex text-xs text-muted-foreground" aria-hidden="true">{days.map((x, i) => <span key={x.date} className="flex-1 text-center whitespace-nowrap">{(days.length - 1 - i) % every === 0 ? <span className={cn("inline-block w-0", ((days.length - 1 - i) / every) % 2 === 1 && "max-sm:hidden")}><span className="-ml-6 inline-block w-12">{shortDate(x.date)}</span></span> : null}</span>)}</div>
    </figure>
  );
}

const NONE: UsageDay[] = [];
export default function Usage() {
  const usage = useStore((s) => s.usage);
  const all = usage?.days ?? NONE;
  const billing = useStore((s) => s.billing);
  const budget = useStore((s) => s.settings.daily_budget_inr);
  const plan = planNow(billing);
  const [range, setRange] = useState("14");
  const days = useMemo(() => all.slice(-Number(range)), [all, range]);
  const sum = days.reduce((n, d) => n + total(d), 0);
  const today = usage ? total(usage.today) : 0;
  const parts = useMemo(() => {
    const all = (usage?.by_step ?? []).map((x) => ({ label: stepName(x.step_type), cost: x.cost_usd * RATE })).sort((a, b) => b.cost - a.cost);
    return all.length > 6 ? [...all.slice(0, 5), { label: "Everything else", cost: all.slice(5).reduce((n, p) => n + p.cost, 0) }] : all;
  }, [usage]);
  const partsSum = parts.reduce((n, p) => n + p.cost, 0);
  const used = all.some((d) => d.calls > 0);

  return (
    <Page
      title="Usage" need={NEED} description="What the AI models cost, in rupees. Jarvis uses a big model only where it matters."
      actions={used && <Pick aria-label="Period" value={range} onChange={setRange} options={[["7", "Last 7 days"], ["14", "Last 14 days"], ["30", "Last 30 days"]]} />}
      skeleton={<div className="grid gap-12 lg:grid-cols-[1.75fr_1fr]"><Skeleton className="h-72" /><Skeleton className="h-72" /></div>}
    >
      {!used ? <EmptyState icon={ChartNoAxesColumn} title="Nothing used yet" action={<Button asChild><Link to="/chat">Ask something</Link></Button>}>Once you chat or start a task, you’ll see what each day cost and what it was spent on.</EmptyState> : (
        <>
          <div className="grid gap-x-12 gap-y-10 lg:grid-cols-[minmax(0,1.75fr)_minmax(0,1fr)]">
            <div className="min-w-0"><p className="tnum text-3xl font-semibold tracking-[-0.028em]">{money(sum)}</p><p className="mb-14 text-muted-foreground">over {days.length} days, about {money(sum / days.length)} a day{usage && usage.unpriced_calls > 0 && ". Some calls have no known price, so the real cost is higher"}</p><Bars days={days} /></div>
            <div className="min-w-0 space-y-9">
              <Section title="Today">
                <p><span className="tnum text-xl font-semibold">{money(today)}</span> <span className="text-muted-foreground">of your {inr(budget)} budget</span></p>
                <div className="mt-2.5 mb-4 h-1.5 overflow-hidden rounded-full bg-secondary" role="meter" aria-label="Today’s budget" aria-valuemin={0} aria-valuemax={budget} aria-valuenow={Math.round(today)}><div className="h-full rounded-full bg-data" style={{ width: `${Math.min(100, (today / budget) * 100)}%` }} /></div>
                <div className="flex items-center justify-between gap-3"><span className="text-muted-foreground" id="budget-label">Daily budget</span><Pick aria-label="Daily budget" value={String(budget)} onChange={(v) => void updateSettings({ daily_budget_inr: Number(v) })} options={[...new Set([10, 25, 50, 100, 250, budget])].sort((a, b) => a - b).map((n) => [String(n), inr(n)] as const)} /></div>
                <p className="mt-2 text-xs text-muted-foreground">A guide for you. Going over it stops nothing, but each bot has its own limit that does.</p>
              </Section>
              <Section title="Where it went" note="Over the last 30 days."><ul className="space-y-3.5">{parts.map((p) => <li key={p.label}><div className="flex justify-between"><span>{p.label}</span><span className="tnum">{money(p.cost)}</span></div><div className="mt-1.5 h-1.5 rounded-full bg-secondary"><div className="h-full rounded-full bg-data transition-[width] duration-500" style={{ width: `${partsSum ? (p.cost / partsSum) * 100 : 0}%` }} /></div></li>)}</ul></Section>
              {billing && plan && <Section title={`${plan.name} plan, today`} action={<Button asChild variant="link" className="px-0"><Link to="/settings/plan">Plans</Link></Button>}>
                {!billing.limits_on ? <p className="text-muted-foreground">Daily limits are turned off on this server.</p> : <dl className="space-y-1.5">{([["Messages", billing.today.messages], ["Web searches", billing.today.searches], ["Tasks", billing.today.tasks], ...(billing.images ? [["Images this month", billing.images] as const] : []), ...(billing.recordings ? [["Recorded minutes this month", billing.recordings] as const] : []), ...(billing.videos?.limit ? [["Videos this month", billing.videos] as const] : [])] as const).map(([k, { used: n, limit: of }]) => <div key={k} className="flex justify-between"><dt className="text-muted-foreground">{k}</dt><dd className="tnum">{num(Math.min(n, of))} of {num(of)}</dd></div>)}</dl>}
              </Section>}
            </div>
          </div>
          <Section title="Day by day" className="mt-12"><DataTable label="Cost for each day" rows={days} columns={COLUMNS} rowId={(d) => d.date} sort={{ id: "date", desc: true }} pageSize={7} /></Section>
        </>
      )}
    </Page>
  );
}
