import { Ellipsis, Play, Plus, Repeat, TriangleAlert } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { toast } from "sonner";
import { EmptyState, Page, Rows, Section } from "@/components/app/page";
import { RoutineSheet } from "@/components/app/routine-form";
import { BotAvatar } from "@/components/app/status";
import { Button } from "@/components/ui/button";
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from "@/components/ui/dropdown-menu";
import { Switch } from "@/components/ui/switch";
import { botOf, deleteRoutine, pauseRoutine, planNow, refresh, runRoutine, UNDO_TOAST_MS, updateSettings, useStore, type RoutineFields } from "@/data/store";
import type { Resource, Routine } from "@/data/types";
import { agoInline, plural, scheduleText, when } from "@/lib/format";
import { HERE, otherClock } from "@/lib/zone";

const IDEAS: Pick<RoutineFields, "name" | "instructions" | "schedule">[] = [
  { name: "Bills due this week", instructions: "Find bills in my email that are due in the next 7 days. List each one with its amount and date.", schedule: { days: [0], time: "09:00", skip: [] } },
  { name: "Market brief", instructions: "Sum up what moved the Indian markets since yesterday, with a source for each point. Keep it to 8 lines.", schedule: { days: [0, 1, 2, 3, 4], time: "09:30", skip: [] } },
  { name: "Weekend ideas", instructions: "Find three things to do near me this weekend, with times and prices.", schedule: { days: [4], time: "17:00", skip: [] } },
];

const NEED: Resource[] = ["bots", "routines", "settings", "billing"];
export default function Routines() {
  const routines = useStore((s) => s.routines);
  const bots = useStore((s) => s.bots);
  const plan = planNow(useStore((s) => s.billing));
  const zone = useStore((s) => s.settings.timezone);
  const tasks = useStore((s) => s.tasks);
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const [sheet, setSheet] = useState<{ open: boolean; routine?: Routine | null; start?: Partial<RoutineFields> }>({ open: false });
  const active = routines.filter((r) => r.schedule && !r.paused).length;

  // Other screens can open the form with the details already in.
  useEffect(() => {
    if (!params.has("new")) return;
    const from = tasks.find((t) => t.id === params.get("task"));
    setSheet({ open: true, start: { ...(from ? { name: from.title.slice(0, 80), instructions: from.request, bot_id: from.bot_id, steps: from.goal ? [] : from.steps.slice(0, 6).map((s) => s.name) } : {}), ...(params.get("bot") ? { bot_id: params.get("bot")! } : {}) } });
    setParams({}, { replace: true });
  }, [params, setParams, tasks]);

  const [scheduled, byHand] = useMemo(() => [routines.filter((r) => r.schedule).sort((a, b) => (a.next_run_at ?? "9").localeCompare(b.next_run_at ?? "9")), routines.filter((r) => !r.schedule)], [routines]);
  const [starting, setStarting] = useState("");
  const run = async (r: Routine) => {
    setStarting(r.id);
    const t = await runRoutine(r);
    setStarting("");
    if (t) toast.success(`“${r.name}” started`, { action: { label: "Watch", onClick: () => navigate(`/tasks/${t.id}`) } });
  };

  const row = (r: Routine) => {
    const bot = botOf(bots, r.bot_id);
    const next = bot.paused || r.paused ? null : r.next_run_at;
    return (
      <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4 sm:px-5">
        <BotAvatar bot={bot} />
        <div className="min-w-0 flex-1 basis-60">
          <button className="text-left text-base font-medium hover:underline" onClick={() => setSheet({ open: true, routine: r })}>{r.name}</button>
          <p className="text-muted-foreground">{r.schedule ? scheduleText(r.schedule) : bot.name}{r.schedule && !r.paused && next && `. Next: ${when(next)}`}{r.paused && ". Paused"}{!r.schedule && r.last_run_at && `. Last run ${agoInline(r.last_run_at)}`}</p>
          {bot.paused && <p className="mt-1 flex items-center gap-1.5"><TriangleAlert className="size-4 text-destructive" aria-hidden="true" /><span>Skipped while <Link to={`/bots/${bot.id}`} className="font-medium text-link hover:underline">{bot.name}</Link> is paused.</span></p>}
          {r.last_error && !bot.paused && <p className="mt-1 flex items-start gap-1.5 [overflow-wrap:anywhere]"><TriangleAlert className="mt-0.5 size-4 shrink-0 text-destructive" aria-hidden="true" />{r.last_error}</p>}
        </div>
        <div className="flex items-center gap-2 max-sm:w-full max-sm:pl-14">
          <Button size="sm" variant="outline" disabled={starting === r.id} onClick={() => void run(r)}><Play />Run now</Button>
          {r.schedule && <Switch aria-label={`Run “${r.name}” on schedule`} className="mx-2 max-sm:ml-auto" checked={!r.paused} onCheckedChange={(on) => void pauseRoutine(r.id, !on).then((ok) => ok && toast.success(on ? `“${r.name}” is on` : `“${r.name}” is paused`))} />}
          <DropdownMenu>
            <DropdownMenuTrigger asChild><Button variant="ghost" size="icon-sm" className="max-sm:last:ml-0" aria-label={`Options for “${r.name}”`}><Ellipsis /></Button></DropdownMenuTrigger>
            <DropdownMenuContent align="end">
              <DropdownMenuItem onSelect={() => setSheet({ open: true, routine: r })}>Edit</DropdownMenuItem>
              {r.last_task_id && <DropdownMenuItem onSelect={() => navigate(`/tasks/${r.last_task_id}`)}>Open last run</DropdownMenuItem>}
              <DropdownMenuItem variant="destructive" onSelect={() => toast("Routine deleted", { description: r.name, duration: UNDO_TOAST_MS, action: { label: "Undo", onClick: deleteRoutine(r.id) } })}>Delete</DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </li>
    );
  };

  return (
    <Page title="Routines" need={NEED} description="Describe a job once and it runs by itself." actions={<Button onClick={() => setSheet({ open: true })}><Plus />New routine</Button>}>
      {routines.length === 0 ? (
        <>
          <EmptyState icon={Repeat} title="What do you check every week?" action={<Button onClick={() => setSheet({ open: true })}><Plus />New routine</Button>}>Bills, news, prices, your inbox. Say what to look for and when, and Jarvis brings you the answer.</EmptyState>
          <Section title="Start from an example" className="mt-10">
            <Rows>{IDEAS.map((i) => <li key={i.name} className="flex flex-wrap items-center gap-x-4 gap-y-3 p-4"><div className="min-w-0 flex-1 basis-60"><h3 className="font-medium">{i.name}</h3><p className="text-muted-foreground">{scheduleText(i.schedule!)}</p></div><Button size="sm" variant="outline" onClick={() => setSheet({ open: true, start: i })}>Use this</Button></li>)}</Rows>
          </Section>
        </>
      ) : (
        <div className="space-y-10">
          {scheduled.length > 0 && otherClock(zone) && (
            <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-xl bg-attention-soft p-5"><div className="min-w-0 flex-1 basis-64"><h2 className="text-base font-semibold">Check your time zone</h2><p>Routines run on {zone.replace(/_/g, " ")} time, but this device is on {HERE.replace(/_/g, " ")} time.</p></div><Button variant="outline" onClick={() => void updateSettings({ timezone: HERE }).then((ok) => { if (ok) { void refresh("routines"); toast.success("Routines now follow this device’s time"); } })}>Use this device’s time</Button></div>
          )}
          {scheduled.length > 0 && <Section title="On a schedule" action={plan && <p className="text-muted-foreground">{active} of {plural(plan.routines, "routine")} on the {plan.name} plan</p>}><Rows>{scheduled.map(row)}</Rows></Section>}
          {byHand.length > 0 && <Section title="Started by you"><Rows>{byHand.map(row)}</Rows></Section>}
        </div>
      )}
      <RoutineSheet {...sheet} onOpenChange={(open) => setSheet((s) => ({ ...s, open }))} />
    </Page>
  );
}
